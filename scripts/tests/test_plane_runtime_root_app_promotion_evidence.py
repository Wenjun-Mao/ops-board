"""Synthetic acceptance rejection matrix; these are not maintenance receipts."""

import copy
import unittest

from test_plane_runtime_root_app_promotion_fixtures import AppPromotionFixture
from test_plane_runtime_root_stage_fixtures import native_id
from common import MaintenanceError
import root_family as R
import root_app_promotion as A
import root_promotion as P


class RootAppPromotionEvidenceTests(unittest.TestCase):
    def test_every_gate_is_required_explicit_passed_live_and_hash_bound(self):
        for name in A.GATES:
            for mutation in ['missing', 'pending', False, 1, 'initial-ready', 'rehearsal', 'bad-hash']:
                with self.subTest(gate=name, mutation=mutation), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    gate = f.acceptance['gates'][name]
                    if mutation == 'missing':
                        f.acceptance['gates'].pop(name)
                    elif mutation == 'rehearsal':
                        gate['scope'] = 'rehearsal'
                    elif mutation == 'bad-hash':
                        gate['evidence_sha256'] = 'not-proof'
                    else:
                        gate['status'] = mutation
                    f.plan()
        f = AppPromotionFixture()
        f.acceptance['gates']['extra'] = f.proof('extra')
        with self.assertRaises(MaintenanceError):
            f.plan()

    def test_readbacks_preparation_rehearsals_and_malformed_acceptance_are_not_acceptance(self):
        for field, value in [('kind', 'reviewed-root-application-phase'), ('kind', 'initial-ready'),
                             ('kind', 'prepared-not-deployed'), ('kind', 'rehearsal-passed'),
                             ('kind', 'accepted-live-root-infrastructure-stage'),
                             ('schema_version', True), ('schema_version', 2), ('project', 'rehearsal')]:
            with self.subTest(field=field, value=value), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.acceptance[field] = value
                f.plan()
        for input_name in ['capture', 'current', 'source', 'intent', 'acceptance']:
            for value in [None, [], True, 'private-do-not-print', {}]:
                with self.subTest(input=input_name, value=value), self.assertRaises(MaintenanceError) as error:
                    f = AppPromotionFixture()
                    setattr(f, input_name, value)
                    f.plan()
                self.assertNotIn('private-do-not-print', str(error.exception))

    def test_all_gate_bindings_and_top_acceptance_reject_stale_mixed_stages(self):
        for name in A.GATES:
            for key in A.BINDING_KEYS:
                with self.subTest(gate=name, key=key), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    f.acceptance['gates'][name][key] = 'old-stage-observation'
                    f.plan()
        for key in A.BINDING_KEYS | {'current_config_sha256', 'target_images', 'outside_baseline_sha256'}:
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.acceptance[key] = 'stale'
                f.plan()

    def test_current_stage_full_eleven_checkpoint_and_all_thirteen_contracts_required(self):
        for field in ['id', 'stage_id', 'capture_sha256', 'image_ids', 'volume_names']:
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.acceptance['checkpoint'][field] = 'old-checkpoint'
                f.plan()
        for mutation in ['omit-image', 'extra-image', 'wrong-image', 'omit-volume', 'extra-volume', 'replace-volume']:
            with self.subTest(mutation=mutation), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                checkpoint = f.acceptance['checkpoint']
                if mutation == 'omit-image':
                    checkpoint['image_ids'].pop('api')
                elif mutation == 'extra-image':
                    checkpoint['image_ids']['foreign'] = A.BACKEND_ID
                elif mutation == 'wrong-image':
                    checkpoint['image_ids']['plane-db'] = A.BACKEND_ID
                elif mutation == 'omit-volume':
                    checkpoint['volume_names'].pop()
                elif mutation == 'extra-volume':
                    checkpoint['volume_names'].append('foreign')
                else:
                    checkpoint['volume_names'][0] = 'foreign'
                f.plan()
        for section in ['contracts', 'role_config_files', 'declared', 'config']:
            for role in R.ROLES:
                with self.subTest(section=section, role=role), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    values = f.capture[section] if section in {'contracts', 'role_config_files'} else f.capture[section]['services']
                    values.pop(role)
                    f.rebind()
                    f.plan()
            with self.subTest(section=section, extra=True), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                values = f.capture[section] if section in {'contracts', 'role_config_files'} else f.capture[section]['services']
                values['foreign'] = copy.deepcopy(values['api'])
                f.rebind()
                f.plan()

    def test_schema_job_binds_actual_id_image_clean_native_state_and_real_history(self):
        changes = [('Id', native_id('fabricated-job')), ('Image', 'sha256:' + 'f' * 64),
                   ('RestartCount', True), ('RestartCount', 1), ('State', {})]
        state_changes = [('StartedAt', ''), ('StartedAt', '0001-01-01T00:00:00Z'),
                         ('StartedAt', '1970-01-01T00:00:00Z'), ('StartedAt', '2026-02-30T00:00:00Z'),
                         ('StartedAt', '2026-10-12T13:00:05-04:00'), ('FinishedAt', ''),
                         ('FinishedAt', '0001-01-01T00:00:00Z'), ('FinishedAt', '2026-10-12T12:00:00Z'),
                         ('FinishedAt', '2026-10-12T13:00:05.123456789Z'),
                         ('Status', 'created'), ('Status', 'running'), ('Running', True), ('Running', 0),
                         ('Paused', True), ('Restarting', True), ('Dead', True), ('OOMKilled', True),
                         ('ExitCode', 1), ('ExitCode', False), ('Pid', 12), ('Pid', False), ('Error', 'failed')]
        for section, key, value in [(None, k, v) for k, v in changes] + [('State', k, v) for k, v in state_changes]:
            with self.subTest(section=section, key=key, value=value), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                native = f.acceptance['gates']['schema_job']['native']
                (native if section is None else native[section])[key] = value
                # Rebind history too: a matching capture must not admit bogus time.
                if key in {'StartedAt', 'FinishedAt'}:
                    f.capture['contracts']['migrator']['job_timestamps'][key] = value
                    f.acceptance['gates']['schema_job']['native_preservation']['job_timestamps'][key] = value
                    f.rebind()
                f.plan()
        for key in ['native', 'native_preservation']:
            with self.subTest(missing=key), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.acceptance['gates']['schema_job'].pop(key)
                f.plan()
        f = AppPromotionFixture()
        f.capture['contracts']['migrator']['host']['RestartPolicy']['Name'] = 'on-failure'
        for config in [f.capture['declared'], f.capture['config']]:
            config['services']['migrator']['deploy']['restart_policy']['condition'] = 'on-failure'
        f.rebind()
        with self.assertRaises(MaintenanceError):
            f.plan()

    def test_native_preservation_requires_each_flag_exact_job_and_shared_proof(self):
        f = AppPromotionFixture()
        valid = f.acceptance['gates']['schema_job']['native_preservation']
        for key in valid:
            for mutation in ['missing', 'wrong']:
                with self.subTest(key=key, mutation=mutation), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    proof = f.acceptance['gates']['schema_job']['native_preservation']
                    if mutation == 'missing':
                        proof.pop(key)
                    else:
                        proof[key] = False if key in A.PRESERVATION_FLAGS else 'wrong'
                    f.plan()
        for key in A.PRESERVATION_FLAGS:
            with self.subTest(key=key), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.acceptance['gates']['schema_job']['native_preservation'][key] = 1
                f.plan()
        f = AppPromotionFixture()
        f.acceptance['gates']['schema_job']['native_preservation']['evidence_sha256'] = native_id('other-valid-proof')
        with self.assertRaises(MaintenanceError):
            f.plan()

    def test_attachments_require_live_genuine_fallback_png_owner_hash_and_denials(self):
        for key in A.ATTACHMENT_FLAGS | {'broad_mime_enabled'}:
            for value in [None, 0, 1, 'passed', False if key != 'broad_mime_enabled' else True]:
                with self.subTest(flag=key, value=value), self.assertRaises(MaintenanceError):
                    f = AppPromotionFixture()
                    f.acceptance['gates']['attachment_policy'][key] = value
                    f.plan()
        for name in A.ATTACHMENT_FLAGS:
            for key in A.GATE_KEYS:
                for mutation in ['missing', 'stale']:
                    with self.subTest(proof=name, key=key, mutation=mutation), self.assertRaises(MaintenanceError):
                        f = AppPromotionFixture()
                        proof = f.acceptance['gates']['attachment_policy']['proofs'][name]
                        if mutation == 'missing':
                            proof.pop(key)
                        else:
                            proof[key] = 'stale'
                        f.plan()
            with self.subTest(missing=name), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                f.acceptance['gates']['attachment_policy']['proofs'].pop(name)
                f.plan()
        for section in ['gate', 'proofs']:
            with self.subTest(section=section), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                gate = f.acceptance['gates']['attachment_policy']
                (gate if section == 'gate' else gate['proofs'])['broad_mime_waiver'] = True
                f.plan()

    def test_outside_full_inventory_native_identity_state_and_baseline_are_exact(self):
        for field in ['image', 'started', 'running', 'restarts', 'project', 'service', 'omit', 'identity']:
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                outside = f.acceptance['gates']['outside_exact']
                identifier = next(iter(outside['after']))
                if field == 'omit':
                    outside['after'].pop(identifier)
                elif field == 'identity':
                    outside['after'][native_id('replacement')] = outside['after'].pop(identifier)
                else:
                    outside['after'][identifier][field] = 'changed'
                f.plan()
        for field, value in [('running', 1), ('restarts', True), ('restarts', -1), ('started', ''),
                             ('image', 'bad'), ('extra', True), ('service', 'api')]:
            with self.subTest(field=field), self.assertRaises(MaintenanceError):
                f = AppPromotionFixture()
                outside = f.acceptance['gates']['outside_exact']
                identifier = next(iter(outside['before']))
                for snapshot in outside.values():
                    if type(snapshot) is dict and identifier in snapshot:
                        snapshot[identifier][field] = value
                f.acceptance['outside_baseline_sha256'] = P.fingerprint(outside['before'])
                f.plan()

    def test_rebound_native_drift_for_all_thirteen_roles_is_not_source_equivalence(self):
        for role in R.ROLES:
            for field in ['env', 'command', 'security', 'mount', 'image', 'provenance', 'networks']:
                with self.subTest(role=role, field=field), self.assertRaises(MaintenanceError) as error:
                    f = AppPromotionFixture()
                    contract = f.capture['contracts'][role]
                    if field == 'env':
                        contract['config']['Env']['SECRET_KEY'] = 'private-do-not-print'
                        f.capture['config']['services'][role]['environment']['SECRET_KEY'] = 'private-do-not-print'
                    elif field == 'command':
                        contract['config']['Cmd'] = ['changed']
                    elif field == 'security':
                        contract['host']['Privileged'] = True
                    elif field == 'mount':
                        contract['mounts']['/foreign'] = {'Destination': '/foreign', 'RW': True,
                            'Type': 'bind', 'Source': '/foreign'}
                    elif field == 'image':
                        contract['image'] = 'sha256:' + 'f' * 64
                    elif field == 'provenance':
                        contract['config']['Labels'][R.PREFIX + 'project'] = 'foreign'
                    else:
                        contract['networks'].append('foreign')
                    f.rebind()
                    f.plan()
                self.assertNotIn('private-do-not-print', str(error.exception))


if __name__ == '__main__':
    unittest.main()
