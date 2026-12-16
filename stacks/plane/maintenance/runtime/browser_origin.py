"""Distinct loopback origins prevent IndexedDB documents mixing recovery actors."""

import copy
import re

from common import MaintenanceError, run, write_json
from credentials import validate_environment
from restore import compose_literals
from configuration import BACKENDS
from family import load, selected


def validate(origin):
    if not isinstance(origin, str) or not re.fullmatch(r'http://localhost:18[0-9]{3}', origin):
        raise MaintenanceError('Rehearsal browser origin must be a reviewed localhost port in 18000-18999')
    return origin


def configure(config, origin, *, roles=BACKENDS):
    validate(origin)
    if not set(roles) <= BACKENDS:
        raise MaintenanceError('Only backend browser origin fields may change')
    result = copy.deepcopy(config)
    for name in roles:
        old = config['services'][name]
        environment = result['services'][name]['environment']
        if not isinstance(environment, dict) or not all(k in environment for k in ['WEB_URL', 'CORS_ALLOWED_ORIGINS']):
            raise MaintenanceError('Expected explicit captured browser origin fields')
        validate(environment['WEB_URL'])
        if environment['CORS_ALLOWED_ORIGINS'] != environment['WEB_URL']:
            raise MaintenanceError('Refuse to replace an unrelated/multiple-origin CORS policy')
        environment['WEB_URL'] = environment['CORS_ALLOWED_ORIGINS'] = origin
        validate_environment('plane', old, result['services'][name])
    return result


def prepare_stopped_origin(family, origin):
    """A reviewed stopped actor only; preserve the historical exited schema job.

    This is not generic resume. All long-lived roles must exist and have cleanly
    exited. No image, volume, credential, command, node, isolation or schema change.
    The caller first records held-writer database/cache/application measurements.
    """
    values = family.inspect(complete=True)
    if any(c['State']['Running'] or c['State']['Status'] != 'exited' or
           c['State']['ExitCode'] != 0 or c['State']['OOMKilled'] for c in values.values()):
        raise MaintenanceError('Origin correction requires a fully clean stopped actor')
    before = family.config()
    after = configure(before, origin, roles=BACKENDS - {'migrator'})
    proof = family.folder / 'browser-origin-correction.json'
    if proof.exists():
        raise MaintenanceError('Origin correction was already attempted; no blind rerun')
    write_json(proof, {'before': before, 'after': after, 'containers': values,
                      'root_cause': 'IndexedDB persists by document ID within browser origin',
                      'historical_migrator_unchanged': True, 'source_fixture_cache_replay_not_preservation': True})
    family.check_outside()
    write_json(family.file, compose_literals(after))
    if family.config() != after:
        raise MaintenanceError('Origin-corrected Compose render differs')
    # Replace only the three changed stopped containers, without starting them.
    # This restores exact inspect fences before any service may write again.
    return create_stopped_roles(family, values, origin)


def create_stopped_roles(family, previous, origin):
    run(['docker', 'compose', '-f', str(family.file), '--profile', 'manual-jobs',
         'up', '--no-start', '--no-deps', '--pull', 'never', 'api', 'worker', 'beat-worker'], timeout=180)
    family.check_outside()
    final = family.inspect(complete=True)
    if any(c['State']['Running'] for c in final.values()):
        raise MaintenanceError('Origin correction unexpectedly started a service')
    if final['migrator']['Id'] != previous['migrator']['Id'] or final['migrator']['State'] != previous['migrator']['State']:
        raise MaintenanceError('Origin correction touched the historical schema job')
    return {'unique_origin': origin, 'schema_job_untouched': True}


def finish_reviewed_cli_refusal(family):
    """Only the sealed invalid-flag attempt, proven to have changed no container."""
    refusal = load(family.folder / 'origin-cli-refusal.json')
    proof = load(family.folder / 'browser-origin-correction.json')
    marker = family.folder / 'origin-cli-correction-attempt.json'
    if (marker.exists() or refusal.get('root_cause') != 'compose create does not support --no-deps' or
            refusal.get('no_container_changed') is not True or family.config() != proof['after']):
        raise MaintenanceError('Not the reviewed unchanged pre-start CLI refusal')
    actual = {c['Id']: c for c in selected(family.project)}
    old = {c['Id']: c for c in proof['containers'].values()}
    if (set(actual) != set(old) or sorted(actual) != refusal['recorded_container_ids'] or
            any(c['State'] != old[i]['State'] or c['Config'] != old[i]['Config'] for i, c in actual.items())):
        raise MaintenanceError('A container changed after the CLI refusal; cannot resume construction')
    family.check_outside()
    write_json(marker, {'no_blind_retry': True, 'supported_operation': 'up --no-start --no-deps'})
    origin = proof['after']['services']['api']['environment']['WEB_URL']
    validate(origin)
    return create_stopped_roles(family, proof['containers'], origin)
