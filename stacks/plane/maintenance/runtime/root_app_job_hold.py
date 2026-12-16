"""Named manual completed-job review, not generic interrupted-driver resume.

Replay every actual phase frame and exclusive start intent from the private
creation receipt. Recheck the live thirteen-row cohort and all external inputs.
Only completed migrator with eight never-started writers is admitted; fresh
new-model/preservation gates are still required. No lifecycle action occurs.
"""

import copy
import json
from pathlib import Path

from archives import sha256
from common import outside_repo
from family import REPO
import root_app_contract as C
import root_app_contract_helpers as H
import root_created_readmission as M
import root_family as R


def load_private(path):
    M.private_file(path)
    return M.K.load(path)


def review(cls, guard, deployment, transition, checkpoint, recreation_folder, folder, *, expected_checkpoint,
           reviewed_source_hashes, lock_held, review_evidence, reviewed_initialization_context, interactive_hold=False):
    from root_app_driver import RootAppDriver, private_record
    from root_recreation import RootRecreation
    R.require(cls is RootAppDriver and lock_held is True, 'Explicit exact completed-job review requires held lock')
    folder = outside_repo(folder, REPO)
    R.require(folder.is_dir() and folder.stat().st_mode & 0o077 == 0,
              'Original private actual driver history required')
    marker = 'explicit-interactive-hold-review.json' if interactive_hold else 'explicit-completed-job-hold-review.json'
    R.require(type(interactive_hold) is bool and not (folder / marker).exists(),
              'Completed-job hold review already consumed; no automatic repeat')
    paths = sorted(folder.glob('session-*.json'))
    R.require(paths and [p.name for p in paths] == [f'session-{i:04d}.json' for i in range(len(paths))],
              'Complete contiguous actual driver history required')
    frames = [load_private(p) for p in paths]
    first = frames[0]
    prestart = load_private(Path(recreation_folder) / 'prestart.json')
    record = C.admit_app_prestart(transition, prestart, first['actual_rows'],
                                initialization_context=reviewed_initialization_context)
    context = json.loads(record._payload)['initialization_context']
    previous, arguments = None, None
    starts = {}
    for i, frame in enumerate(frames):
        R.require((frame['held'] is False or (interactive_hold and data_phase(frame) == 'admin-running'))
                  and frame['automatic_resume'] is False
                  and frame['owner_acceptance_pending'] is True and frame['source_hashes'] == reviewed_source_hashes
                  and frame['index_sha256'] == expected_checkpoint,
                  'Held/automatic/stale driver history cannot authorize this review')
        data = json.loads(frame['phase_payload'])
        last_allowed = C.PHASES.index('admin-running') + 1 if interactive_hold else C.PHASES.index('preservation-admitted')
        R.require(data['phase'] in C.PHASES[:last_allowed],
                  'Completed-job review refuses any previously started application writers')
        if i:
            phase = data['phase']
            repeated = phase == record.review()['phase']
            if not repeated:
                previous = record
                arguments = {'phase': phase, 'expected_starting_roles': list(C.PHASE_STARTS[phase])}
            if phase in C.INFRA_PHASES:
                role = C.PHASE_STARTS[phase][0]
                arguments['start_intent'] = load_private(folder / (role + '-start-intent.json'))
                starts[role] = arguments['start_intent']
            if phase == 'infrastructure-ready':
                arguments['readiness_gate'] = data['readiness_gate']
            if phase == 'preservation-admitted':
                arguments['preservation_gate'] = data['gate']
            if 'fast_completion_start_intent' in data and phase == 'migrator-completed' and record.review()['phase'] == 'infrastructure-ready':
                intent = load_private(folder / 'migrator-start-intent.json')
                record = record.admit_genuine_fast_completion(frame['actual_rows'], start_intent=intent)
                arguments = {'fast_completion': True, 'start_intent': intent}
            else:
                record = previous.advance(frame['actual_rows'], **arguments)
        replayed = json.loads(record._payload)
        # Old records retain raw ExecIDs from genuine health/maintenance queries;
        # compare the named dynamic observation separately, never static config.
        for payload in [replayed, data]:
            payload['statics'] = {role: H.raw_static(row) for role, row in payload['raw'].items()}
            for row in payload['raw'].values():
                row.pop('ExecIDs', None)
        R.require(R.frozen(replayed) == R.frozen(data)
                  and data['initialization_context'] == context,
                  'Stored phase differs from replayed real native history')
    target_phase = 'admin-running' if interactive_hold else 'migrator-completed'
    R.require(record.review()['phase'] == target_phase,
              'Only genuine completed schema job with never-started writers may be reviewed')
    initial = H.owned(first['actual_rows'], transition.review()['role_config_files'])
    intent = load_private(folder / 'migrator-start-intent.json')
    R.require(intent == {'role': 'migrator', 'container_id': initial['migrator']['Id'],
        'image_id': initial['migrator']['Image'], 'prior_started_at': initial['migrator']['State']['StartedAt'],
        'prior_finished_at': initial['migrator']['State']['FinishedAt'], 'automatic_retry': False},
        'Actual exclusive job intent differs from the genuine creation frame')
    evidence = outside_repo(review_evidence, REPO)
    load_private(evidence)
    recreation = M.admit(RootRecreation, guard, deployment, transition, checkpoint, recreation_folder,
        expected_checkpoint=expected_checkpoint, reviewed_source_hashes=reviewed_source_hashes,
        lock_held=lock_held, review_evidence=Path(recreation_folder).parent / 'prestart-contract-diagnostic.json',
        existing_admission=True, recorded_values=first['actual_rows'])
    value = object.__new__(RootAppDriver)
    value._held, value._phase, value._last_raw, value._serial = False, record, copy.deepcopy(frames[-1]['actual_rows']), len(frames)
    value.folder, value._recreation, value.deployment = folder, recreation, deployment
    value._transition, value._review = transition, transition.review()
    value._initialization_context = R.frozen(reviewed_initialization_context)
    value._candidate, value._hashes = R.frozen(recreation._candidate), R.frozen(reviewed_source_hashes)
    value._outside, value._index, value._index_sha = guard._outside, Path(checkpoint), expected_checkpoint
    value._foundation_sha = M.K.validate(checkpoint)['foundation_manifest_sha256']
    R.require(all(f['foundation_sha256'] == value._foundation_sha for f in frames), 'Foundation binding differs')
    value._prestart, value._prestart_sha = prestart, sha256(Path(recreation_folder) / 'prestart.json')
    value._previous, value._arguments = previous, arguments
    value._gates, value._client = {'old-read', 'new-read'} if interactive_hold else {'old-read'}, None
    load_private(folder / 'old-readonly.json')
    if interactive_hold:
        load_private(folder / 'new-readonly.json')
    value.inspect()
    private_record(folder / marker, {
        'review_evidence_sha256': sha256(evidence), 'actual_history_sha256': {p.name: sha256(p) for p in paths},
        'no_lifecycle_actions': True, 'automatic_resume': False, 'preservation_still_pending': True})
    value._snapshot('explicit-interactive-hold-reviewed' if interactive_hold else 'explicit-completed-job-hold-reviewed')
    return value


def data_phase(frame):
    return json.loads(frame['phase_payload'])['phase']
