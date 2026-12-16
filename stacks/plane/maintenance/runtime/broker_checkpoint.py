"""Explicit owned fixture checkpoint, never a general drain exception.

Caller holds the shared lock and supplies the application's recorded pre-stop
inventory. All real app queues must be empty; one exactly proved synthetic
message stays ready/unconsumed for upgrade/recovery verification. No resume.
"""

from pathlib import Path

import broker_fixture as F
import broker_state as Q
import cache
import checkpoints
import database
import storage_inventory
from common import MaintenanceError, write_json
from family import CORE, INFRA, Family, stop


def retained(state, proof, projects):
    F.validate(proof, projects)
    state = Q.validate(state)
    found = [q for q in state['queues'] if (q['vhost'], q['name']) == (proof['vhost'], proof['queue'])]
    if len(found) != 1:
        raise MaintenanceError('Retained fixture requires one exact native queue')
    queue = found[0]
    expected = {'messages': 1, 'messages_ready': 1, 'messages_unacknowledged': 0,
                'messages_persistent': 1, 'consumers': 0, 'message_bytes': proof['body_length'],
                'message_bytes_ready': proof['body_length'], 'message_bytes_unacknowledged': 0,
                'type': 'classic', 'durable': True, 'auto_delete': False, 'exclusive': False,
                'policy': '', 'operator_policy': '', 'arguments': [['x-queue-type', 'longstr', 'classic']]}
    if any(type(queue[key]) != type(value) or queue[key] != value for key, value in expected.items()):
        raise MaintenanceError('Retained native message counts/bytes/topology differ from its proof')
    if any(q['messages'] or q['consumers'] for q in state['queues'] if q is not queue):
        raise MaintenanceError('Non-fixture application work/consumers refuse a retained-message checkpoint')
    return {'one_confirmed_owned_fixture_retained': True, 'all_other_queues_empty_without_consumers': True}


def capture(family, destination, proof, application):
    if not isinstance(family, Family):
        raise MaintenanceError('Retained fixture checkpoints require an owned isolated Family')
    destination = Path(destination)
    if destination.parent != family.folder or destination.exists() or proof['source_project'] != family.project:
        raise MaintenanceError('Fixture checkpoint requires its own actor and a fresh local destination')
    values = family.inspect(complete=True)
    if 'migrator' in values:
        job = values['migrator']['State']
        if (job['Running'] is not False or job['Status'] != 'exited'
                or type(job['ExitCode']) is not int or job['ExitCode'] != 0 or job['OOMKilled'] is not False):
            raise MaintenanceError('Fixture checkpoint refuses an active/unclean schema job')
    for name in CORE - set(INFRA):
        state = values[name]['State']
        if (state['Running'] is not False or state['Status'] != 'exited'
                or type(state['ExitCode']) is not int or state['ExitCode'] != 0 or state['OOMKilled'] is not False):
            raise MaintenanceError('Every application role must already be cleanly held stopped')
    if any(not values[name]['State']['Running'] for name in INFRA):
        raise MaintenanceError('Fixture checkpoint requires its owned running infrastructure')
    broker = Q.snapshot(family)
    fence = retained(broker['state'], proof, family.registry['projects'].values())
    F.inventory(values['plane-mq']['Id'], proof, 1)
    F.topology(values['plane-mq']['Id'], proof)
    db = database.fingerprints(values['plane-db']['Id'])
    # The scheduler preflight excludes deleted model rows in this isolated path.
    tables = {'users': 'users', 'workspaces': 'workspaces', 'projects': 'projects',
              'issues': 'issues', 'assets': 'file_assets'}
    if any(type(application['counts'][key]) is not int or application['counts'][key] != db[table]['rows']
           for key, table in tables.items()):
        raise MaintenanceError('Recorded application counts differ from the held native database')
    native_storage = storage_inventory.inventory(family, destination.name + '-held-fixture')
    bucket = family.config()['services']['api']['environment']['AWS_S3_BUCKET_NAME']
    selected = [b for b in native_storage['buckets'] if b['bucket']['Name'] == bucket]
    if len(selected) != 1:
        raise MaintenanceError('Captured application bucket is missing/duplicated')
    objects = [{'key': o['key'], 'bytes': o['bytes'], 'sha256': o['sha256'],
                'content_type': o['head']['ContentType']} for o in selected[0]['objects']]
    if objects != application['objects']:
        raise MaintenanceError('Recorded app objects differ from held native storage')
    cached = cache.snapshot(family)
    evidence = {'fixture': proof, 'native_broker': broker, 'storage': native_storage, 'fence': fence}
    write_json(family.folder / 'retained-fixture-stop-intent.json', evidence)
    for name in reversed(INFRA):
        stop(values[name]['Id'])
    digest = checkpoints.capture(family, destination, db, application, cached, family.registry['helper'],
                                 broker_fixture=evidence)
    return {'manifest_sha256': digest, **fence, 'writers_resumed': False}
