"""Explicit native first starts for an admitted Root 4-app recreation.

Decision: Created apps are not RootFamily members. Replay RootAppPhase, retain
actual thirteen-row frames, and bind the completed RootRecreation session rather
than accept an arbitrary phase constructor. Caller holds maintenance.lock for
the entire session. Each start has an exclusive durable intent; failures hold
the session for operator review, with no retry, resume, rollback or cleanup.

Named fast completion admits a real Created->Exited job only through the pure
model's dedicated extension, binding this driver's exclusive fsynced start intent.
No synthetic Running history. Ordinary phase progression remains strict.
Private snapshots contain secrets; they are interruption evidence, not resume
authority. Native preservation/readiness attestations are reviewed by the caller.

Entrypoint: RootAppDriver(completed_recreation, fresh_private_folder, lock_held=True,
reviewed_initialization_context=caller_reviewed_context). Context shape is defined
in root_app_initialization.validate_context; its native defaults/network statics
are rechecked every action and frozen in the private phase/session snapshots.
Explicitly start each INFRA_ORDER role; aggregate one AppReadonlyReader old-model
read, then admit_infrastructure(caller_reviewed_gate). Start migrator once and
observe_job until genuinely completed (or admit its actual fast exit). Aggregate
one new-model read, then admit_preservation(caller_reviewed_gate). Start the five
interactive roles, AppNativeRootView.interactive_gate(expected_inventory), then
worker/worker_gate, beat-worker/beat_gate, proxy LAST, and final_family readback.
No returned proof is deployment/owner acceptance. Native qualification pending.
"""

import copy
from functools import wraps
import json
import os

from archives import sha256
from common import MaintenanceError, docker_json, outside_repo, run
from family import REPO
import root_app_contract as C
import root_app_contract_helpers as H
import root_checkpoint as K
from root_diagnostics import private_failure
import root_family as R
import root_app_initialization as I
from root_recreation import RootRecreation, source_hashes, creation_provenance


def private_record(path, value):
    """Exclusive complete write plus file and directory durability."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write((R.frozen(value) + '\n').encode())
        output.flush()
        os.fsync(output.fileno())
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def bounded_operation(function):
    @wraps(function)
    def call(self, *args, **kwargs):
        try:
            R.require(not self._held, 'Root app session held; operator review required')
            return function(self, *args, **kwargs)
        except Exception as error:
            self._held = True
            try:
                self._snapshot('held')
                private_failure(self.folder, 'refusal.json', error)
            except Exception:
                pass
            raise MaintenanceError('Root app execution held; private evidence retention attempted; operator review required') from None
    return call


class RootAppDriver:
    """No RootFamily inheritance, public arbitrary proof loader or bulk startup."""

    @classmethod
    def review_interactive_hold(cls, source_guard, deployment, transition, checkpoint, recreation_folder,
                                folder, *, expected_checkpoint, reviewed_source_hashes, lock_held,
                                review_evidence, reviewed_initialization_context):
        """Exact five-interactive-role hold; worker/beat/ingress still never started."""
        from root_app_job_hold import review
        return review(cls, source_guard, deployment, transition, checkpoint, recreation_folder, folder,
            expected_checkpoint=expected_checkpoint, reviewed_source_hashes=reviewed_source_hashes,
            lock_held=lock_held, review_evidence=review_evidence,
            reviewed_initialization_context=reviewed_initialization_context, interactive_hold=True)

    @classmethod
    def review_completed_job_hold(cls, source_guard, deployment, transition, checkpoint, recreation_folder,
                                  folder, *, expected_checkpoint, reviewed_source_hashes, lock_held,
                                  review_evidence, reviewed_initialization_context):
        """Explicitly replay genuine receipts at the completed-job/no-writer hold."""
        from root_app_job_hold import review
        return review(cls, source_guard, deployment, transition, checkpoint, recreation_folder, folder,
            expected_checkpoint=expected_checkpoint, reviewed_source_hashes=reviewed_source_hashes,
            lock_held=lock_held, review_evidence=review_evidence,
            reviewed_initialization_context=reviewed_initialization_context)

    def __init__(self, recreation, folder, *, lock_held, reviewed_initialization_context=None):
        self._held, self._phase, self._last_raw, self._serial = False, None, None, 0
        self.folder = outside_repo(folder, REPO)
        try:
            R.require(lock_held is True and type(recreation) is RootRecreation,
                      'Completed Root recreation and caller-held maintenance lock required')
            R.require(not self.folder.exists(), 'Fresh session required; no automatic resume')
            self._recreation = recreation
            self.deployment = recreation.deployment
            R.validate_deployment(self.deployment)
            self._transition = recreation.transition
            self._review = self._transition.review()
            I.validate_context(reviewed_initialization_context, self._review['declared'])
            self._initialization_context = R.frozen(reviewed_initialization_context)
            R.require(self._review['stage_id'] == '4-app', 'Only Root 4-app admitted')
            H.same(H.effective_declaration(self._review), self._review['declared'],
                   'Persistent authored source contract required; no projection bypass')
            self._candidate = R.frozen(recreation._candidate)
            self._hashes = R.frozen(recreation.hashes)
            self._outside = recreation.source._outside
            self._index = recreation._checkpoint
            self._index_sha = recreation._checkpoint_hash
            manifest = K.validate(self._index)
            self._foundation_sha = manifest['foundation_manifest_sha256']
            self._prestart = K.load(recreation.folder / 'prestart.json')
            self._prestart_sha = sha256(recreation.folder / 'prestart.json')
            R.require((recreation.folder / 'create-attempt.json').is_file(), 'Real recreation attempt required')
            H.same(K.load(self._index / 'root-contracts.json'), recreation._old_capture,
                   'Index source admission differs')
            recorded = H.owned(K.load(self._index / 'containers.json'),
                               recreation._old_capture['role_config_files'])
            H.same({role: R.contract(row) for role, row in recorded.items()},
                   recreation._old_capture['contracts'], 'Cold source generation differs')
            self._previous, self._arguments = None, None
            self._gates = set()
            self._client = None
            self._inputs()
            rows = self._inventory()
            self._phase = C.admit_app_prestart(self._transition, self._prestart, rows,
                                             initialization_context=json.loads(self._initialization_context))
            self._last_raw = copy.deepcopy(rows)
            self.folder.mkdir(mode=0o700)
            self._snapshot('admitted')
        except Exception as error:
            if self.folder.parent.is_dir() and self.folder.parent.stat().st_mode & 0o077 == 0:
                private_failure(self.folder.parent, self.folder.name + '-admission-refusal.json', error)
            raise MaintenanceError('Root app session admission refused; no native starts') from None

    def __repr__(self):
        return '<RootAppDriver private session>'

    def _inputs(self):
        R.validate_deployment(self.deployment)
        I.recheck_native(json.loads(self._initialization_context))
        H.same(source_hashes(self.deployment, self._recreation._runtime), json.loads(self._hashes),
               'Source/dotenv/runtime secret hashes changed')
        R.require(R.frozen(self.deployment.resolve_config()) == self._candidate,
                  'Full Root resolved candidate changed')
        H.same(creation_provenance(self.deployment, self._recreation._old_capture,
                                  self._review['target_services']), self._review['creation_provenance'],
               'Current Compose provenance changed')
        manifest = K.validate(self._index)
        R.require(sha256(self._index / 'manifest.json') == self._index_sha
                  and manifest['foundation_manifest_sha256'] == self._foundation_sha,
                  'Root index or foundation seal changed')
        R.require(sha256(self._recreation.folder / 'prestart.json') == self._prestart_sha,
                  'Completed recreation admission changed')
        for target in self._review['target_images'].values():
            actual = docker_json('image', 'inspect', target['reference'])[0]
            H.same(actual, json.loads(self._transition._payload)['metadata'][target['reference']],
                   'Target image metadata/reference changed')

    def _inventory(self):
        ids = run(['docker', 'ps', '-aq']).split()
        rows = docker_json('inspect', *ids) if ids else []
        if self._client is not None:
            name, image = self._client
            clients = [row for row in rows if row['Name'] == '/' + name]
            R.require(len(clients) <= 1, 'Duplicate owned reader')
            for row in clients:
                labels = row['Config'].get('Labels') or {}
                R.require(row['Image'] == image and labels.get('ops-board.root-app-reader') == name,
                          'Transient reader identity differs')
            rows = [row for row in rows if row not in clients]
        R.require(R.frozen(R.outside_snapshot(rows)) == self._outside,
                  'Complete outside container snapshot changed')
        return [row for row in rows if (row['Config'].get('Labels') or {}).get(R.PREFIX + 'project') == 'ops-board'
                and (row['Config'].get('Labels') or {}).get(R.PREFIX + 'service') in R.ROLES]

    def _same_phase(self, rows):
        data = json.loads(self._phase._payload)
        values = H.owned(rows, self._review['role_config_files'])
        for role, actual in values.items():
            prior = data['raw'][role]
            H.same(H.raw_static(actual), data['statics'][role], 'Raw static native frame changed')
            if prior['State']['Running']:
                H.state(actual, 'running', retained_finish=prior['State']['FinishedAt'])
                H.state_progress(actual['State'], prior['State'])
            else:
                H.same(actual['State'], prior['State'], 'Held or completed native history changed')
                H.same(actual['RestartCount'], prior['RestartCount'], 'Native retries changed')
        if self._previous is None:
            return C.admit_app_prestart(self._transition, self._prestart, rows,
                                       initialization_context=json.loads(self._initialization_context))
        if self._arguments.get('fast_completion'):
            return self._previous.admit_genuine_fast_completion(rows, start_intent=self._arguments['start_intent'])
        return self._previous.advance(rows, **self._arguments)

    def _observe(self, rows, arguments=None):
        self._last_raw = copy.deepcopy(rows)
        R.require(all(not row['State']['Running'] or row['State'].get('Health', {}).get('Status') != 'unhealthy'
                      for row in rows), 'Running native role is unhealthy')
        if arguments is None and self._phase.review()['phase'] == 'migrator-running':
            values = H.owned(rows, self._review['role_config_files'])
            if values['migrator']['State']['Status'] == 'exited':
                arguments = {'phase': 'migrator-completed', 'expected_starting_roles': []}
        if arguments is None:
            self._phase = self._same_phase(rows)
        else:
            if arguments.get('fast_completion'):
                next_phase = self._phase.admit_genuine_fast_completion(rows, start_intent=arguments['start_intent'])
            else:
                next_phase = self._phase.advance(rows, **arguments)
            self._previous, self._arguments = self._phase, copy.deepcopy(arguments)
            self._phase = next_phase

    def _check(self, arguments=None):
        self._inputs()
        self._observe(self._inventory(), arguments)
        return H.owned(self._last_raw, self._review['role_config_files'])

    def _snapshot(self, status):
        private_record(self.folder / f'session-{self._serial:04d}.json', self.session_snapshot() | {'status': status})
        self._serial += 1

    def session_snapshot(self):
        """Detached PRIVATE interruption evidence; never a constructor input."""
        return {'held': self._held, 'phase_payload': self._phase._payload if self._phase else None,
                'actual_rows': copy.deepcopy(self._last_raw), 'source_hashes': json.loads(self._hashes),
                'initialization_context': json.loads(self._initialization_context),
                'index_sha256': self._index_sha, 'foundation_sha256': self._foundation_sha,
                'automatic_resume': False, 'owner_acceptance_pending': True}

    @bounded_operation
    def inspect(self):
        return copy.deepcopy(self._check())

    def current_phase(self):
        """The current immutable PRIVATE reviewed phase, not resume permission."""
        return self._phase

    @bounded_operation
    def _native_call(self, command, *, timeout=120):
        """Internal reader/query boundary; callers cannot supply lifecycle argv."""
        R.require(command[:2] in (['docker', 'exec'], ['docker', 'run'], ['docker', 'rm']),
                  'Only reviewed reader/query calls allowed')
        self._check()
        try:
            return run(command, timeout=timeout)
        finally:
            self._check()

    def _settle_reader(self):
        """Cleanup only the exact uniquely labelled owned transient, even held."""
        name, image = self._client
        try:
            self._check()
            ids = run(['docker', 'ps', '-aq', '--filter', 'name=^/' + name + '$']).split()
            if ids:
                rows = docker_json('inspect', *ids)
                R.require(len(rows) == 1 and rows[0]['Name'] == '/' + name and rows[0]['Image'] == image
                          and rows[0]['Config']['Labels'].get('ops-board.root-app-reader') == name,
                          'Cleanup refuses a foreign transient')
                run(['docker', 'rm', '-f', rows[0]['Id']], timeout=30)
        finally:
            self._client = None
            self._check()

    @bounded_operation
    def start(self, role):
        phase = self._phase.review()['phase']
        next_phase = C.PHASES[C.PHASES.index(phase) + 1] if phase != C.PHASES[-1] else None
        R.require(next_phase == role + '-running', 'Only the immediate next exact role may start')
        required = {'worker': 'interactive', 'beat-worker': 'worker', 'proxy': 'beat'}.get(role)
        R.require(required is None or required in self._gates, 'Native application readiness/control/drain gate pending')
        values = self._check()
        if role in {'worker', 'beat-worker'}:
            from root_app_reader import AppNativeRootView
            private_record(self.folder / (role + '-prestart-hazards.json'), AppNativeRootView(self)._hazards())
            values = self._check()
        row = values[role]
        intent = {'role': role, 'container_id': row['Id'], 'image_id': row['Image'],
                  'prior_started_at': row['State']['StartedAt'], 'prior_finished_at': row['State']['FinishedAt'],
                  'automatic_retry': False}
        private_record(self.folder / (role + '-start-intent.json'), intent)
        attempt_sha = sha256(self.folder / (role + '-start-intent.json'))
        arguments = {'phase': next_phase, 'expected_starting_roles': [role]}
        if role in C.INFRA_ORDER:
            arguments['start_intent'] = intent
        try:
            run(['docker', 'start', row['Id']], timeout=60)
        finally:
            self._inputs()
            rows = self._inventory()
            self._last_raw = copy.deepcopy(rows)
            attempt = self.folder / (role + '-start-intent.json')
            R.require(attempt.is_file() and not attempt.is_symlink() and attempt.stat().st_mode & 0o077 == 0
                      and sha256(attempt) == attempt_sha,
                      'Exclusive start intent changed during native call')
            if role == 'migrator' and H.owned(rows, self._review['role_config_files'])[role]['State']['Status'] == 'exited':
                arguments = {'fast_completion': True, 'start_intent': intent}
            self._observe(rows, arguments)
            self._snapshot('observed-start')
        return self._phase

    @bounded_operation
    def admit_infrastructure(self, gate):
        self._check()
        R.require('old-read' in self._gates, 'Fresh old-model prewriter read required')
        self._check({'phase': 'infrastructure-ready', 'expected_starting_roles': [], 'readiness_gate': gate})
        self._snapshot('infrastructure-ready')
        return self._phase

    @bounded_operation
    def observe_job(self):
        R.require(self._phase.review()['phase'] in {'migrator-running', 'migrator-completed'},
                  'Only the explicitly started real job may be observed')
        self._check()
        self._snapshot('job-readback')
        return self._phase

    @bounded_operation
    def admit_preservation(self, gate):
        self._check()
        R.require('new-read' in self._gates, 'Fresh new-model post-job read required')
        self._check({'phase': 'preservation-admitted', 'expected_starting_roles': [], 'preservation_gate': gate})
        self._snapshot('preservation-admitted')
        return self._phase

    @bounded_operation
    def final_family(self):
        self._check()
        R.require(self._phase.review()['phase'] == 'proxy-running' and 'beat' in self._gates,
                  'Final capture requires complete cohort and genuine completed job')
        guard = R.RootFamily(self.deployment, self.folder, self._phase.review()['final_capture'], json.loads(self._outside))
        guard.inspect(complete=True)
        self._snapshot('final-family-readback')
        return guard
