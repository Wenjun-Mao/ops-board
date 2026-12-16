"""Isolated cache measurements (ADR 014); caller holds shared maintenance locks.

Only elapsed absolute deadlines permit loss. Probes never mount actor data or
join another network, and cannot be substituted for application acceptance.
"""

import json
import re

from common import MaintenanceError, docker_json, run, write_json
from cohort import app_targets
from configuration import BACKENDS
from family import INFRA, load


SNAPSHOT = r'''import base64,hashlib,json,redis
def encode(value):
 if isinstance(value,bytes):return {'base64':base64.b64encode(value).decode()}
 if isinstance(value,dict):return {str(k):encode(v) for k,v in value.items()}
 if isinstance(value,(list,tuple)):return [encode(v) for v in value]
 return value
r=redis.Redis(host='plane-redis',port=6379,socket_timeout=10,socket_connect_timeout=10)
info=r.info()
configuration=r.config_get('save','appendonly','appendfsync','databases','maxmemory','maxmemory-policy','dir','dbfilename')
keys={}
for db in range(int(configuration['databases'])):
 c=redis.Redis(host='plane-redis',db=db,socket_timeout=10,socket_connect_timeout=10)
 for key in sorted(set(c.scan_iter())):
  pipe=c.pipeline(transaction=True);pipe.type(key);pipe.dump(key);pipe.pexpiretime(key)
  kind,dump,expires=pipe.execute()
  if kind==b'none':continue
  if dump is None or expires < -1:raise RuntimeError('Inconsistent key observation')
  entry={'type':kind.decode(),'dump_sha256':hashlib.sha256(dump).hexdigest(),'expires_ms':expires}
  if kind==b'stream':
   groups=c.xinfo_groups(key);pending=[]
   for group in groups:
    items=[];lower='-'
    while True:
     batch=c.xpending_range(key,group['name'],min=lower,max='+',count=1000)
     items.extend({k:v for k,v in item.items() if k!='time_since_delivered'} for item in batch)
     if len(batch)<1000:break
     lower=b'('+batch[-1]['message_id']
    if len(items)!=group['pending']:raise RuntimeError('Stream pending inventory changed')
    pending.append(items)
   entry['stream']={'entries':encode(c.xrange(key)),'groups':encode(groups),'pending':encode(pending)}
  keys[f'{db}:{base64.b64encode(key).decode()}']=entry
now=r.time();now=now[0]*1000+now[1]//1000
# A key captured early in the scan may expire before its closing timestamp.
keys={k:v for k,v in keys.items() if v['expires_ms']==-1 or v['expires_ms']>now}
print(json.dumps({'version':info.get('valkey_version',info.get('redis_version')),'configuration':configuration,'acl':r.acl_list(),'keys':keys,'server_time_ms':now,'persistence':{k:info[k] for k in ['loading','rdb_last_bgsave_status','aof_enabled']}}))
'''

PUBSUB = r'''import json,redis,uuid
r=redis.Redis(host='plane-redis',socket_timeout=10,socket_connect_timeout=10)
client=redis.Redis(host='plane-redis',socket_timeout=10,socket_connect_timeout=10)
channel='ops-board:maintenance:pubsub:'+uuid.uuid4().hex;payload=uuid.uuid4().hex
with client.pubsub() as subscriber:
 subscriber.subscribe(channel)
 message=subscriber.get_message(timeout=10)
 if not message or message['type']!='subscribe':raise RuntimeError('Subscription not acknowledged')
 if r.publish(channel,payload)!=1:raise RuntimeError('Independent subscriber not reached')
 message=subscriber.get_message(timeout=10)
 if not message or message['type']!='message' or message['data'].decode()!=payload:raise RuntimeError('Payload changed')
 subscriber.unsubscribe(channel)
print(json.dumps({'distinct_client_publish_subscribe_passed':True}))
'''


def probe(family, script):
    """A bounded --rm client using the frozen backend, not the API container."""
    values, config = family.inspect(), family.config()
    if not values.get("plane-redis", {}).get("State", {}).get("Running"):
        raise MaintenanceError("Cache probe requires the owned running cache")
    targets = app_targets(family.registry, family.actor, BACKENDS)
    image = targets["api"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image) or any(
            targets.get(name) != image or config["services"][name]["image"] != image for name in BACKENDS):
        raise MaintenanceError("Cache client requires all four frozen backend roles")
    metadata = docker_json("image", "inspect", image)[0]
    if metadata["Id"] != image or metadata["Config"].get("Volumes"):
        raise MaintenanceError("Cache client image identity or no-data-volume contract differs")
    command = ["docker", "run", "--rm", "--pull", "never", "--read-only", "--cap-drop", "ALL",
               "--security-opt", "no-new-privileges:true", "--tmpfs", "/tmp:rw,mode=1777",
               "--network", family.project + "_recovery", "--label", "ops-board.cache-probe=" + family.project,
               "--entrypoint", "python", image, "-c", "import signal; signal.alarm(105)\n" + script]
    try:
        return json.loads(run(command, timeout=120))
    except ValueError:
        raise MaintenanceError("Cache probe did not return valid JSON") from None
    finally:
        # The in-client alarm expires before the Docker client timeout. A leftover
        # client is a foreign network member and fails Family's post-probe fence.
        try:
            family.inspect()
        finally:
            family.check_outside()


def preserved(before, after):
    """Exact configuration/ACL and key state, except demonstrably elapsed TTLs."""
    try:
        now, prior = after["server_time_ms"], before["server_time_ms"]
        if any(type(value) is not int or value < 0 for value in [now, prior]) or now < prior:
            raise MaintenanceError("Cache observation clock is invalid or went backwards")
        if before["configuration"] != after["configuration"] or before["acl"] != after["acl"]:
            raise MaintenanceError("Cache configuration or ACL changed")
        expected = {}
        for key, entry in before["keys"].items():
            expiry = entry["expires_ms"]
            if type(expiry) is not int or expiry < -1:
                raise MaintenanceError("Cache key has an invalid absolute deadline")
            if expiry == -1 or expiry > now:
                expected[key] = entry
        if expected != after["keys"]:
            raise MaintenanceError("Cache keys/types/dumps/deadlines/stream groups or pending state changed")
    except (KeyError, TypeError):
        raise MaintenanceError("Incomplete cache preservation inventory") from None
    return {"before_keys": len(before["keys"]), "after_keys": len(expected),
            "legitimately_expired": len(before["keys"]) - len(expected), "unexpired_keys_exact": True}


def snapshot(family):
    """Read cache state without requiring a forever-fixed fixture key count."""
    value = probe(family, SNAPSHOT)
    persistence = value["persistence"]
    if persistence["loading"] or persistence["rdb_last_bgsave_status"] != "ok":
        raise MaintenanceError("Cache persistence is not ready/healthy")
    return value


def pre_writer(family, expected=None):
    """Capture and prove imported cache before any schema/application job exists."""
    if set(family.inspect()) - set(INFRA):
        raise MaintenanceError("Pre-writer cache proof refuses previously constructed writers/jobs")
    expected = load(family.folder / "expected-cache.json") if expected is None else expected
    actual = snapshot(family)
    write_json(family.folder / "cache-before-writers.json", actual)
    proof = preserved(expected, actual)
    write_json(family.folder / "cache-preservation.json", proof)
    family.check_outside()
    return {"snapshot": actual, "preservation": proof}


def pubsub(family):
    result = probe(family, PUBSUB)
    if result != {"distinct_client_publish_subscribe_passed": True}:
        raise MaintenanceError("Independent cache pubsub proof failed")
    return result
