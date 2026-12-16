"""Accept restored migration state, never a fabricated/repeated schema job."""

import hashlib
from datetime import datetime, timezone
from pathlib import Path
import re

import checkpoints
import database
from configuration import APPS, BACKENDS
from common import MaintenanceError, write_json
from family import INFRA, load


def migration_fingerprint(container):
    data = database.sql(container, "SET TIME ZONE 'UTC'; COPY (SELECT to_jsonb(t)::text FROM public.django_migrations"
                        + ' t ORDER BY to_jsonb(t)::text COLLATE "C") TO STDOUT')
    return {'rows': len(data.splitlines()), 'sha256': hashlib.sha256(data.encode()).hexdigest()}


def proof_file(path):
    try:
        return load(path)
    except (OSError, ValueError) as error:
        raise MaintenanceError('Missing or invalid native schema proof') from error


def actual_job(job, config):
    try:
        state = job['State']
        started = datetime.fromisoformat(state['StartedAt'].replace('Z', '+00:00'))
        finished = datetime.fromisoformat(state['FinishedAt'].replace('Z', '+00:00'))
        valid = (isinstance(job['Id'], str) and re.fullmatch(r'[0-9a-f]{64}', job['Id']) and
                 job['Config']['Labels']['com.docker.compose.project'] == config['name'] and
                 state['Running'] is False and state['Status'] == 'exited' and
                 type(state['ExitCode']) is int and state['ExitCode'] == 0 and state['OOMKilled'] is False and
                 started.tzinfo is not None and finished.tzinfo is not None and
                 datetime(1970, 1, 1, tzinfo=timezone.utc) < started <= finished and
                 job['Image'] == config['services']['migrator']['image'])
    except (KeyError, TypeError, ValueError, AttributeError):
        valid = False
    if not valid:
        raise MaintenanceError('Predecessor lacks an actual cleanly completed schema job')


def source(family, checkpoint, *, seen=None):
    checkpoint = Path(checkpoint).resolve()
    if not checkpoint.is_relative_to(family.root) or checkpoint == family.folder:
        raise MaintenanceError('Restored schema requires a retained checkpoint from this run')
    seen = set() if seen is None else set(seen)
    if checkpoint in seen or len(seen) >= len(family.registry['projects']):
        raise MaintenanceError('Schema predecessor ancestry is cyclic or exceeds registered actors')
    seen.add(checkpoint)
    if load(checkpoint / 'manifest.json').get('format') == 'plane-root-checkpoint-index-1':
        from root_checkpoint import approved_source
        return approved_source(family, checkpoint)
    manifest = checkpoints.validate(checkpoint)
    config = load(checkpoint / 'compose.json')
    if config['name'] not in family.registry['projects'].values() or config['name'] == family.project:
        raise MaintenanceError('Schema predecessor is not a distinct registered actor')
    if any(config['services'][n]['image'] != family.config()['services'][n]['image'] for n in APPS):
        raise MaintenanceError('Restored application images differ from the migrated predecessor')
    jobs = [c for c in load(checkpoint / 'containers.json')
            if c['Config']['Labels'].get('com.docker.compose.service') == 'migrator']
    # Later checkpoints may descend from a restored actor with no schema job. They
    # must carry the original proof chain instead of manufacturing an exited job.
    if not jobs:
        ancestor = proof_file(checkpoint / 'schema-predecessor.json')
        original, _ = source(family, ancestor['checkpoint'], seen=seen)
        if original != ancestor['manifest_sha256']:
            raise MaintenanceError('Migration ancestry identity differs')
    elif len(jobs) != 1:
        raise MaintenanceError('Predecessor lacks an actual cleanly completed schema job')
    else:
        actual_job(jobs[0], config)
    return checkpoints.sha256(checkpoint / 'manifest.json'), manifest


def prove_restored(family, checkpoint):
    values = family.inspect()
    if set(values) != set(INFRA) or any(not c['State']['Running'] for c in values.values()):
        raise MaintenanceError('Restored schema proof requires only running infrastructure before writers')
    digest, manifest = source(family, checkpoint)
    imported = load(family.folder / 'import.json')
    if (imported.get('source_manifest_sha256') != digest or len(imported.get('volumes', {})) != 11 or
            set(imported.get('volumes', {})) != set(family.config()['volumes']) or
            any(v.get('files_metadata_exact') is not True for v in imported['volumes'].values())):
        raise MaintenanceError('Restored schema lacks its matched eleven-volume import')
    expected = load(Path(checkpoint) / 'database.json')
    actual = database.fingerprints(values['plane-db']['Id'])
    if expected != actual:
        raise MaintenanceError('Restored native database differs before app writers')
    # Root baseline/PG/cache copies follow their frozen source version, not the
    # modern isolated candidate's default. No job is repeated to obtain proof.
    database.gate(database.catalog(values['plane-db']['Id']), version=manifest.get('database_version', '150019'))
    proof = {'checkpoint': str(Path(checkpoint).resolve()), 'manifest_sha256': digest,
             'database_complete_fingerprints_exact': True, 'migrations': actual['django_migrations'],
             'schema_job_rerun': False}
    write_json(family.folder / 'restored-schema.json', proof)
    family.check_outside()
    return proof


def require_restored(family, values):
    proof = proof_file(family.folder / 'restored-schema.json')
    digest, _ = source(family, proof['checkpoint'])
    if (digest != proof['manifest_sha256'] or proof.get('database_complete_fingerprints_exact') is not True or
            proof.get('schema_job_rerun') is not False or
            migration_fingerprint(values['plane-db']['Id']) != proof['migrations']):
        raise MaintenanceError('Restored migration state no longer matches its sealed source')
    family.check_outside()
