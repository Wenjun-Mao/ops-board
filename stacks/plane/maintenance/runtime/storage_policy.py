"""Native denied presigned policies using the shipped signer and existing provider."""

import json
import tempfile
import uuid

from common import MaintenanceError, docker_json, run, write_json
from configuration import BACKENDS


PROBE = r'''import signal;signal.alarm(105)
import os,sys,json,uuid,copy,base64,ast,hashlib,boto3,xml.etree.ElementTree as ET,requests
from pathlib import Path
from botocore.exceptions import ClientError
os.environ.update(json.loads(sys.stdin.read()))
# Importing plane also initializes Celery. Compile only the unchanged pure signer
# bodies from the frozen image; no application process or module is patched.
source=Path('/code/plane/settings/storage.py').read_bytes()
tree=ast.parse(source)
definition=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='S3Storage')
definition.bases=[];definition.decorator_list=[]
definition.body=[n for n in definition.body if isinstance(n,ast.FunctionDef) and n.name in {'__init__','generate_presigned_post'}]
assert {n.name for n in definition.body}=={'__init__','generate_presigned_post'}
namespace={'os':os,'boto3':boto3,'ClientError':ClientError}
exec(compile(ast.fix_missing_locations(ast.Module(body=[definition],type_ignores=[])),'frozen-shipped-signer','exec'),namespace)
s=namespace['S3Storage']()
results=[]
keys=[]
for kind in ['signature','mime','oversize','empty','key']:
 key='ops-board-maintenance/policy-probe-'+uuid.uuid4().hex+'.txt'
 keys.append(key)
 signed=s.generate_presigned_post(key,'text/plain',8,expiration=120)
 assert signed is not None
 fields=copy.deepcopy(signed['fields'])
 policy=json.loads(base64.b64decode(fields['policy']))
 assert ['content-length-range',1,8] in policy['conditions'] and {'Content-Type':'text/plain'} in policy['conditions']
 data=b'probe'
 if kind=='signature':
  value=fields['x-amz-signature'];fields['x-amz-signature']=('0' if value[0]!='0' else '1')+value[1:]
 elif kind=='mime':fields['Content-Type']='text/html'
 elif kind=='oversize':data=b'012345678'
 elif kind=='empty':data=b''
 elif kind=='key':fields['key']=key+'-changed';keys.append(fields['key'])
 response=requests.post(signed['url'],data=fields,files={'file':('probe.txt',data)},timeout=10)
 try:code=ET.fromstring(response.content).findtext('Code')
 except ET.ParseError:code=None
 results.append({'case':kind,'status':response.status_code,'code':code})
missing=[]
for key in keys:
 try:s.s3_client.head_object(Bucket=s.aws_storage_bucket_name,Key=key)
 except ClientError as error:
  if error.response['Error']['Code'] not in ['404','NoSuchKey','NotFound']:raise
  missing.append(key)
print(json.dumps({'results':results,'no_probe_objects_created':len(missing)==len(keys),
 'signer_source_sha256':hashlib.sha256(source).hexdigest(),'signer_method_bodies_unmodified':True}))
'''


def client(family, script):
    values, config = family.inspect(), family.config()
    if not values['plane-minio']['State']['Running']:
        raise MaintenanceError('Native policy probe requires its owned storage engine')
    image = config['services']['api']['image']
    if any(config['services'][n]['image'] != image for n in BACKENDS):
        raise MaintenanceError('Storage probe requires the frozen shared backend cohort')
    info = docker_json('image', 'inspect', image)[0]
    if info['Id'] != image or info['Config'].get('Volumes'):
        raise MaintenanceError('Storage probe image identity or no-data-mount contract differs')
    names = ['AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_S3_BUCKET_NAME', 'AWS_REGION',
             'AWS_S3_ENDPOINT_URL', 'MINIO_ENDPOINT_URL', 'USE_MINIO', 'MINIO_ENDPOINT_SSL', 'SIGNED_URL_EXPIRATION']
    environment = {k: v for k, v in config['services']['api']['environment'].items() if k in names and v is not None}
    command = ['docker', 'run', '--rm', '-i', '--pull', 'never', '--read-only', '--cap-drop', 'ALL',
               '--security-opt', 'no-new-privileges:true', '--tmpfs', '/tmp:rw,mode=1777',
               '--network', family.project + '_recovery', '--label', 'ops-board.storage-probe=' + family.project,
               '--entrypoint', 'python', image, '-c', script]
    try:
        # Credentials stay in a private pipe/file descriptor, not argv or evidence.
        with tempfile.TemporaryFile() as stream:
            stream.write(json.dumps(environment).encode());stream.seek(0)
            result = json.loads(run(command, timeout=120, input_file=stream))
    except MaintenanceError as error:
        cause = error.__cause__
        write_json(family.folder / ('storage-client-refusal-' + uuid.uuid4().hex + '.json'),
                   {'stdout': (getattr(cause, 'stdout', None) or b'').decode(errors='replace'),
                    'stderr': (getattr(cause, 'stderr', None) or b'').decode(errors='replace')})
        raise
    finally:
        try:
            family.inspect()
        finally:
            family.check_outside()
    return result


def verify(family):
    result = client(family, PROBE)
    write_json(family.folder / 'native-invalid-storage-policies.json', result)
    expected = [('signature', 403, 'SignatureDoesNotMatch'), ('mime', 403, 'AccessDenied'),
                ('oversize', 400, 'EntityTooLarge'), ('empty', 400, 'EntityTooSmall'), ('key', 403, 'AccessDenied')]
    if (result['no_probe_objects_created'] is not True or
            [(r['case'], r['status'], r['code']) for r in result['results']] != expected):
        raise MaintenanceError('Native invalid policy was not denied exactly; retain unexpected objects/evidence')
    return result
