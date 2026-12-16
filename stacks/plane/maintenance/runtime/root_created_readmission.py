"""One explicit reviewed admission of real Created replacements, no lifecycle.

The original cold source, exclusive attempt and actual replacement identities
must exist. A corrected pure contract can re-admit them without another create,
inventing job history, resuming writers, or loading a partial driver snapshot.
"""

import os
from pathlib import Path

from archives import sha256
from common import outside_repo, write_json
from family import REPO, selected
import root_checkpoint as K
import root_family as R
from root_recreation import RootRecreation, source_hashes
from root_stage_contract import RootStageTransition
from root_stage_start_contract import effective_declaration


def private_file(path):
    R.require(path.is_file() and not path.is_symlink() and path.stat().st_mode & 0o077 == 0,
              'Original creation/readmission evidence must be private regular files')


def admit(cls, guard, deployment, transition, checkpoint, folder, *, expected_checkpoint,
          reviewed_source_hashes, lock_held, review_evidence, existing_admission=False, recorded_values=None,
          mode_context=None):
    R.require(cls is RootRecreation and type(guard) is R.RootFamily
              and type(transition) is RootStageTransition and lock_held is True,
              'Exact source/stage and caller-held lock required for explicit readmission')
    R.validate_deployment(deployment)
    folder = outside_repo(folder, REPO)
    R.require(type(existing_admission) is bool and folder.is_dir() and folder.stat().st_mode & 0o077 == 0,
              'Private original creation attempt required')
    R.require((folder / 'prestart.json').exists() is existing_admission,
              'Original completed/unadmitted receipt selection differs')
    for name in ['intent.json', 'create-attempt.json', 'creation-refusal.json']:
        private_file(folder / name)
    evidence = outside_repo(review_evidence, REPO)
    private_file(evidence)
    R.require(K.load(folder / 'create-attempt.json') == {'attempted': True, 'automatic_retry': False},
              'Original exclusive one-attempt intent differs')
    index = outside_repo(checkpoint, REPO)
    K.validate(index)
    R.require(sha256(index / 'manifest.json') == expected_checkpoint,
              'Exact original Root/foundation checkpoint required')
    old = guard.reviewed_capture()
    R.require(K.load(index / 'root-contracts.json') == old, 'Original source capture differs')
    review = transition.review()
    R.require(transition.creation_declaration() == review['declared'],
              'Only the exactly proved authored Created source graph may be re-admitted')
    if mode_context is not None:
        from root_mount_initialization import validate_context
        validate_context(mode_context, review)
        native_engine = R.docker_json('info')
        R.require(native_engine['ID'] == mode_context['engine_id'] and
            native_engine['SecurityOptions'] == mode_context['security_options'] and
            K.load(evidence).get('inherited_mode_context') == mode_context,
            'Reviewed inherited mode context differs from the current native engine/evidence')
    intent = {'kind': 'root-recreation-no-start', 'stage': review['stage_id'],
              'checkpoint': str(index), 'checkpoint_sha256': expected_checkpoint,
              'source_hashes': reviewed_source_hashes, 'review': review,
              'starts_containers': False, 'automatic_retry': False}
    R.require(K.load(folder / 'intent.json') == intent, 'Original creation intent/source/stage differs')
    rows = K.load(index / 'containers.json')
    transition.review_stopped_source(rows)
    recorded = R.owned(rows, old['role_config_files'])
    R.require(recorded_values is None or existing_admission is True,
              'Historical creation frames require an already admitted creation receipt')
    values = recorded_values if recorded_values is not None else [row for row in selected('ops-board')
              if row['Config'].get('Labels', {}).get(R.PREFIX + 'service') in R.ROLES]
    owned = R.owned(values, review['role_config_files'])
    targets = set(review['target_services'])
    for role in R.ROLES - targets:
        actual, previous = owned[role], recorded[role]
        R.require(actual['Id'] == previous['Id'] and all(actual['State'][k] == previous['State'][k]
                  for k in ['Status', 'Running', 'ExitCode', 'OOMKilled', 'StartedAt', 'FinishedAt'])
                  and actual['RestartCount'] == previous['RestartCount'],
                  'Untouched infrastructure must remain the exact original cold generation')
    result = transition.admit_prestart(values, recreated_ids={r: owned[r]['Id'] for r in targets}, mode_context=mode_context)
    value = object.__new__(RootRecreation)
    value.source, value.deployment, value.transition, value.review = guard, deployment, transition, review
    value._old_capture, value.folder = old, folder
    value._candidate = deployment.resolve_config()
    R.require([str(p) for p in deployment.compose_inputs] == review['config_files']
              and R.scope(value._candidate) == review['declared'], 'Current candidate source differs')
    value._runtime, value.hashes = guard.config(), dict(reviewed_source_hashes)
    value._checkpoint, value._checkpoint_hash = index, expected_checkpoint
    value._inputs()
    path = folder / 'reviewed-postcreate-admission.json'
    record = {'kind': 'explicit-reviewed-actual-postcreate-admission',
              'review_evidence_sha256': sha256(evidence), 'checkpoint_sha256': expected_checkpoint,
              'prestart': result, 'repeated_cli_creation': False, 'automatic_resume': False}
    if existing_admission:
        private_file(path)
        private_file(folder / 'prestart.json')
        R.require(K.load(path) == record and K.load(folder / 'prestart.json') == result,
                  'Existing creation receipt differs from exact current never-started cohort')
        return value
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write((R.frozen(record) + '\n').encode())
        output.flush()
        os.fsync(output.fileno())
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    write_json(folder / 'prestart.json', result)
    return value
