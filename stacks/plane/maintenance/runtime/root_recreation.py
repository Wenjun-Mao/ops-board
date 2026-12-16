"""Explicit never-started Root recreation after a sealed coherent checkpoint.

This is not an upgrade runner: it starts nothing, repeats no schema job and
never rolls back/resumes on failure. The caller holds the maintenance lock.
"""

import os
from pathlib import Path

from archives import sha256
from common import MaintenanceError, docker_json, outside_repo, run, write_json
from family import REPO, selected
import root_checkpoint
from root_family import RootFamily, frozen, require, scope, validate_deployment
from root_stage_contract import RootStageTransition
from root_runtime_files import runtime_hashes
from root_diagnostics import private_failure


def source_hashes(deployment, runtime_config=None):
    """Bind the include sources and existing dotenv inputs, without their values."""
    paths = set(deployment.compose_inputs) | {REPO / '.env', REPO / 'stacks/plane/plane.env'}
    paths |= set((REPO / 'stacks').glob('*/compose.yaml'))
    result = {}
    for path in sorted(paths):
        require(path.is_file() and not path.is_symlink(), 'Root source input is missing or unsafe')
        result[str(path)] = sha256(path)
    return {'sources': result, 'runtime_inputs': runtime_hashes(
        scope(deployment.resolve_config()) if runtime_config is None else runtime_config)}


def creation_provenance(deployment, old_capture, roles):
    validate_deployment(deployment)
    args = deployment.compose
    return {'compose_version': run(['docker', 'compose', 'version', '--short']).strip(),
            'environment_files': [args[i + 1] for i, arg in enumerate(args) if arg == '--env-file'],
            'replacement_labels': {role: old_capture['declared']['services'][role].get('container_name') or role + '-1'
                                   for role in roles}}


class RootRecreation:
    @classmethod
    def load_admitted_created_cohort(cls, source_guard, candidate_deployment, transition, checkpoint, folder,
                                    *, expected_checkpoint, reviewed_source_hashes, lock_held, review_evidence):
        """Recheck a completed creation receipt before any first native starts."""
        from root_created_readmission import admit
        return admit(cls, source_guard, candidate_deployment, transition, checkpoint, folder,
                     expected_checkpoint=expected_checkpoint, reviewed_source_hashes=reviewed_source_hashes,
                     lock_held=lock_held, review_evidence=review_evidence, existing_admission=True)

    @classmethod
    def review_completed_creation(cls, source_guard, candidate_deployment, transition, checkpoint, folder,
                                 *, expected_checkpoint, reviewed_source_hashes, lock_held, review_evidence,
                                 mode_context=None):
        """Explicitly re-admit an actual failed postcreate check; never rerun CLI."""
        from root_created_readmission import admit
        return admit(cls, source_guard, candidate_deployment, transition, checkpoint, folder,
                     expected_checkpoint=expected_checkpoint, reviewed_source_hashes=reviewed_source_hashes,
                     lock_held=lock_held, review_evidence=review_evidence, mode_context=mode_context)

    def __init__(self, source_guard, candidate_deployment, transition, checkpoint, folder,
                 *, expected_checkpoint, reviewed_source_hashes, lock_held):
        require(lock_held is True, 'Root recreation requires the caller-held maintenance lock')
        require(isinstance(source_guard, RootFamily) and isinstance(transition, RootStageTransition),
                'Root recreation requires separately reviewed Root and stage contracts')
        validate_deployment(candidate_deployment)
        self.source = source_guard
        self.deployment = candidate_deployment
        self.transition = transition
        self.review = transition.review()
        declaration = transition.creation_declaration()
        self._old_capture = source_guard.reviewed_capture()
        self.folder = outside_repo(folder, REPO)
        require(not self.folder.exists(), 'Root recreation attempt must be fresh')
        require(self.review['config_files'] == [str(p) for p in candidate_deployment.compose_inputs],
                'Root recreation source paths differ from review')
        candidate = candidate_deployment.resolve_config()
        require(scope(candidate) == declaration, 'Candidate source differs from reviewed stage')
        self._candidate = candidate
        self.hashes = dict(reviewed_source_hashes)
        self._runtime = source_guard.config()
        require(source_hashes(candidate_deployment, self._runtime) == self.hashes,
                'Root source/dotenv/runtime hashes changed')
        value = root_checkpoint.validate(checkpoint)
        require(sha256(Path(checkpoint) / 'manifest.json') == expected_checkpoint,
                'Root recreation checkpoint identity differs')
        contracts = root_checkpoint.load(Path(checkpoint) / 'root-contracts.json')
        require(contracts == source_guard.reviewed_capture(), 'Root checkpoint does not bind the admitted source')
        require(value['source_root'] == str(REPO), 'Root checkpoint source differs')
        stopped = source_guard.inspect()
        transition.review_stopped_source(list(stopped.values()))
        self._checkpoint = Path(checkpoint)
        self._checkpoint_hash = expected_checkpoint
        self._cold_generation(stopped)
        self.folder.mkdir(mode=0o700)
        write_json(self.folder / 'intent.json', {'kind': 'root-recreation-no-start',
                   'stage': self.review['stage_id'], 'checkpoint': str(Path(checkpoint).resolve()),
                   'checkpoint_sha256': expected_checkpoint, 'source_hashes': self.hashes,
                   'review': self.review, 'starts_containers': False, 'automatic_retry': False})

    def _inputs(self):
        require(source_hashes(self.deployment, self._runtime) == self.hashes,
                'Root source/dotenv/runtime hashes changed')
        require(frozen(self.deployment.resolve_config()) == frozen(self._candidate),
                'Root resolved candidate changed')
        require(creation_provenance(self.deployment, self._old_capture, self.review['target_services']) ==
                self.review['creation_provenance'], 'Root current creation provenance changed')
        root_checkpoint.validate(self._checkpoint)
        require(sha256(self._checkpoint / 'manifest.json') == self._checkpoint_hash,
                'Root checkpoint identity changed')
        for item in self.review['target_images'].values():
            require(docker_json('image', 'inspect', item['reference'])[0]['Id'] == item['id'],
                    'Root target image reference changed')
        self.source.check_outside()

    def _cold_generation(self, stopped):
        recorded = root_checkpoint.load(self._checkpoint / 'containers.json')
        expected = {c['Config']['Labels']['com.docker.compose.service']: c for c in recorded}
        require(set(expected) == set(stopped) and len(recorded) == len(stopped),
                'Root checkpoint native scope differs')
        for role, actual in stopped.items():
            require(actual['Id'] == expected[role]['Id'] and all(
                actual['State'].get(k) == expected[role]['State'].get(k)
                for k in ['Status', 'Running', 'ExitCode', 'OOMKilled', 'StartedAt', 'FinishedAt']),
                'Root checkpoint is not this exact cold generation')

    def create(self):
        require(not (self.folder / 'create-attempt.json').exists(), 'Root creation was already attempted')
        self._inputs()
        stopped = self.source.inspect()
        self.transition.review_stopped_source(list(stopped.values()))
        self._cold_generation(stopped)
        path = self.folder / 'create-attempt.json'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, b'{"attempted":true,"automatic_retry":false}\n')
            os.fsync(fd)
        finally:
            os.close(fd)
        directory = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        try:
            # Compose create has no --no-deps. This supported creation-only form
            # excludes dependencies and does not start the selected containers.
            run(self.deployment.compose + ['--profile', 'manual-jobs', 'up', '--no-start', '--no-deps',
                '--pull', 'never', '--no-build', '--force-recreate', *self.review['target_services']], timeout=180)
            self._inputs()
            values = selected('ops-board')
            roles = set(self.review['target_services'])
            scoped = [c for c in values if c['Config']['Labels'].get('com.docker.compose.service')
                      in self.review['config']['services']]
            ids = {c['Config']['Labels']['com.docker.compose.service']: c['Id'] for c in scoped
                   if c['Config']['Labels']['com.docker.compose.service'] in roles}
            result = self.transition.admit_prestart(scoped, recreated_ids=ids)
            write_json(self.folder / 'prestart.json', result)
            return result
        except Exception as error:
            # Subprocess exceptions can include expanded secrets in their argv.
            try:
                private_failure(self.folder, 'creation-refusal.json', error)
            finally:
                raise MaintenanceError('Root recreation refused; retain the checkpoint and attempt for review') from None
