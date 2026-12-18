"""Tests for the one-way, fenced Kuma staging operation. No Docker or live inputs."""

from contextlib import redirect_stderr
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maintenance"))
import cleanup
from common import MaintenanceError
import kuma_bundle as B
import kuma_restore as R
import kuma_restore_policy as P
import kuma_volume as V


class RestoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.root = self.folder / "checkout"
        self.state = self.folder / "state"
        for path in (self.root, self.state, self.root / "secrets"):
            path.mkdir(mode=0o700)
        self.env = (f"UPTIME_KUMA_ADMIN_USERNAME=\nUPTIME_KUMA_ADMIN_PASSWORD_FILE={B.ADMIN}\n"
                    f"UPTIME_KUMA_BOOTSTRAP_CONFIG={B.REGISTRY}\nUPTIME_KUMA_NETWORK=frontends\n"
                    "UPTIME_KUMA_DB_TYPE=embedded-mariadb\nUPTIME_KUMA_ENABLE_EMBEDDED_MARIADB=1\n"
                    "UNRELATED=do-not-change\n").encode()
        self.environment = self.root / ".env"
        self.environment.write_bytes(self.env)
        self.environment.chmod(0o600)
        self.snap = P.Snapshot(self.folder, "f" * 64, {"last_heartbeat": 2501},
                               {p: b"not-a-credential" for p in P.PRIVATE}, {"user": "tester"}, False)

    def test_no_activation_action_implicit_restore_or_unconfirmed_stage(self):
        self.assertIsNone(R.parse([]).action)
        args = ["--generation", "example", "--last-heartbeat", "123", "--manifest-sha256", "f" * 64]
        for argv in (["apply"], ["activate"], ["stage", *args], ["verify"], ["preview", *args],
                     ["stage", *args, "--confirm", "yes"], ["stage", *args, "--drill"]):
            with self.subTest(argv=argv), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                R.parse(argv)

    def test_operator_cli_refuses_the_source_host_before_lock_or_docker(self):
        with patch.object(R, "ROOT", self.root), patch.object(R, "lock") as lock, \
             patch.object(R, "host_preview") as preview:
            with self.assertRaises(MaintenanceError):
                R.main([])
            lock.assert_not_called()
            preview.assert_not_called()

    def test_target_reserve_includes_future_backups(self):
        data = {"files": {"sql": {"bytes": 40 * 1024**2}}}
        self.assertGreaterEqual(R.plan_space(8 * R.GIB, data), 2 * R.GIB)
        with self.assertRaises(MaintenanceError):
            R.plan_space(11 * R.GIB, data)

    def test_stage_requires_matching_recent_proof(self):
        expected = {"engine": "arm", "source": "one", "history": "A"}
        with patch.object(R.time, "time", return_value=10000):
            proof = R.receipt(self.state, "verified.json", expected)
            R.read_verification(proof, expected)
        with patch.object(R.time, "time", return_value=10900):
            R.read_verification(proof, expected)
        for now, delta in ((9999, {}), (10901, {}), (10001, {"engine": "other"}),
                           (10001, {"source": "two"}), (10001, {"history": "B"})):
            with self.subTest(now=now, delta=delta), patch.object(R.time, "time", return_value=now), \
                 self.assertRaisesRegex(MaintenanceError, "stale or mismatched"):
                R.read_verification(proof, {**expected, **delta})

    def test_reverify_refreshes_only_the_same_source(self):
        with patch.object(R.time, "time", return_value=10000):
            proof = R.receipt(self.state, "verified.json", {"source": "a"})
        with patch.object(R.time, "time", return_value=11000):
            R.receipt(self.state, proof.name, {"source": "a"}, renew=True)
            R.read_verification(proof, {"source": "a"})
            with self.assertRaises(MaintenanceError):
                R.receipt(self.state, proof.name, {"source": "b"}, renew=True)
            R.read_verification(proof, {"source": "a"})

    def test_verify_does_not_touch_volume_or_install_config(self):
        with patch.object(R, "verify_import", return_value="history"), \
             patch.object(R, "binding", return_value={"engine": "arm", "history": "history"}), \
             patch.object(R, "destination") as create, patch.object(P, "install_private") as publish:
            R.operate(self.root, self.state, "arm", self.snap)
            create.assert_not_called()
            publish.assert_not_called()
        self.assertEqual(self.environment.read_bytes(), self.env)

    def test_login_failure_cannot_publish(self):
        with patch.object(R, "verify_import", return_value="history"), \
             patch.object(R, "binding", return_value={"engine": "arm", "history": "history"}), \
             patch.object(R, "destination"), patch.object(P.Snapshot, "recheck"), \
             patch.object(R, "worker_scope"), patch.object(P, "install_private") as publish, \
             patch.object(R, "check_application", side_effect=MaintenanceError("login failed")):
            R.operate(self.root, self.state, "arm", self.snap)
            with self.assertRaisesRegex(MaintenanceError, "login failed"):
                R.operate(self.root, self.state, "arm", self.snap, stage=True)
            publish.assert_not_called()
        self.assertFalse((self.state / "kuma-staged.json").exists())

    def test_private_files_and_environment_are_never_replaced_if_occupied(self):
        for name in P.PRIVATE:
            path = self.root / name
            path.write_bytes(b"existing")
            with self.assertRaises(MaintenanceError):
                P.install_private(self.root, self.snap, self.env)
            self.assertEqual(path.read_bytes(), b"existing")
            path.unlink()
        self.assertEqual(self.environment.read_bytes(), self.env)

    def test_linked_destination_and_environment_drift_refused(self):
        path = self.root / B.PAIR
        path.symlink_to("missing")
        with self.assertRaises(MaintenanceError):
            P.target_files(self.root)
        path.unlink()
        self.environment.write_bytes(self.env + b"UNRELATED2=changed\n")
        with self.assertRaises(MaintenanceError):
            P.install_private(self.root, self.snap, self.env)
        self.assertFalse(list((self.root / "secrets").iterdir()))

    def test_only_username_and_three_private_files_published(self):
        P.install_private(self.root, self.snap, self.env)
        self.assertEqual(self.environment.read_bytes(), self.env.replace(b"USERNAME=\n", b"USERNAME=tester\n"))
        B.private(self.environment)
        self.assertEqual({str(p.relative_to(self.root)) for p in (self.root / "secrets").iterdir()}, set(P.PRIVATE))
        for name in P.PRIVATE:
            B.private(self.root / name)
        with self.assertRaises(MaintenanceError):
            P.install_private(self.root, self.snap, self.env)
        self.assertNotIn("not-a-credential", repr(self.snap))

    def make_backup(self, image=B.IMAGE, revision=P.SOURCE_REVISION):
        name = "kuma-20261218T123000Z-0123456789ab"
        with B.staging(self.state) as work:
            for archive, rows in (
                ("config.tar", {x: b"sample" for x in B.CONFIG | B.TELEGRAM}),
                ("data.tar", {"db-config.json": b'{"type":"embedded-mariadb","ssl":false}'}),
            ):
                with tarfile.open(work / archive, "w") as tar:
                    for k, data in rows.items():
                        member = tarfile.TarInfo(k)
                        member.size = len(data)
                        tar.addfile(member, io.BytesIO(data))
                (work / archive).chmod(0o600)
            (work / "database.sql").write_bytes(b"fixture")
            (work / "database.sql").chmod(0o600)
            saved = B.publish(work, name, {"tables": 28, "users": 1, "monitors": 9, "bindings": 1,
                                           "heartbeats": 2021, "last_heartbeat": 2501}, revision, image=image)
        return saved, hashlib.sha256((saved / "manifest.json").read_bytes()).hexdigest()

    def test_wrong_source_digest_watermark_or_changed_bundle_blocks_use(self):
        saved, checksum = self.make_backup()
        with patch.object(P, "saved_client", return_value=({}, {})):
            for digest, last in (("0" * 64, 2501), (checksum, 2021)):
                with self.assertRaises(MaintenanceError):
                    P.snapshot(self.root, saved, digest, last)
            snap = P.snapshot(self.root, saved, checksum, 2501)
            (saved / "database.sql").write_bytes(b"changed")
            with self.assertRaises(MaintenanceError):
                snap.recheck()

    def test_wrong_architecture_rejected(self):
        saved, checksum = self.make_backup(image=B.ARM_IMAGE)
        with self.assertRaisesRegex(MaintenanceError, "AMD64"):
            P.snapshot(self.root, saved, checksum, 2501)

    def test_synthetic_bundle_never_accepted_for_production(self):
        saved, checksum = self.make_backup(revision=P.FIXTURE)
        with self.assertRaisesRegex(MaintenanceError, "AMD64"):
            P.snapshot(self.root, saved, checksum, 2501)

    def test_active_monitors_block_persistent_import(self):
        db = Mock()
        db.query.return_value = [str(i) for i in P.IDS if i != 7]
        with self.assertRaisesRegex(MaintenanceError, "paused"):
            P.paused(db, self.snap)

    def test_wrong_frontend_or_source_compose_cannot_redirect_homepage(self):
        import yaml

        target = yaml.safe_load((R.ROOT / B.REGISTRY).read_bytes())
        (self.root / B.REGISTRY).parent.mkdir(parents=True)
        policy = (R.ROOT / P.ALERTS).read_bytes()
        (self.root / P.ALERTS).write_bytes(policy)
        (self.root / B.REGISTRY).write_text(json.dumps(target))
        for name in (B.REGISTRY, P.ALERTS):
            (self.root / name).chmod(0o644)
        source = json.loads(json.dumps(target))
        for item in source["monitors"]:
            item.pop("frontend_url", None)
        files = {B.REGISTRY: json.dumps(source).encode(), P.ALERTS: policy, B.KUMA + "/compose.yaml": b"bad"}
        with self.assertRaisesRegex(MaintenanceError, "Compose revision"):
            P.source_contract(self.root, files, False)
        target["monitors"][0]["frontend_url"] = "http://grafana:3000"
        (self.root / B.REGISTRY).write_text(json.dumps(target))
        with self.assertRaisesRegex(MaintenanceError, "platform route"):
            P.source_contract(self.root, files, True)

    def test_changes_during_verification_block_any_publication(self):
        with patch.object(R, "verify_import", return_value="history"), \
             patch.object(R, "binding", side_effect=[{"target": "initial"}, {"target": "changed"}]), \
             patch.object(R, "destination") as create, patch.object(R, "receipt") as proof:
            with self.assertRaisesRegex(MaintenanceError, "changed"):
                R.operate(self.root, self.state, "arm", self.snap)
            create.assert_not_called()
            proof.assert_not_called()


class VolumeTests(unittest.TestCase):
    def test_live_volume_never_eligible_for_synthetic_cleanup(self):
        volume = V.Destination(Path("/tmp"))
        self.assertEqual(volume.volume, "uptime-kuma-data")
        with patch.object(cleanup, "inventory") as inventory, self.assertRaises(MaintenanceError):
            volume.discard_fixture()
        inventory.assert_not_called()

    def test_occupied_destination_checked_before_create(self):
        volume = V.Destination(Path("/tmp"))
        with patch.object(V, "run", return_value=volume.volume) as run:
            with self.assertRaises(MaintenanceError):
                volume.provision()
            run.assert_called_once_with(["docker", "volume", "ls", "-q"])

    def test_create_race_requires_marker_even_if_labels_match(self):
        volume = V.Destination(Path("/tmp"))
        info = {"Name": volume.volume, "Driver": "local", "Labels": {
            cleanup.LABEL: volume.owner, V.VOLUME_LABEL: volume.key, V.MARKER: "old"}}
        with patch.object(V, "vacant"), patch.object(V, "run", return_value=volume.volume), \
             patch.object(V, "docker_json", return_value=[info]):
            with self.assertRaisesRegex(MaintenanceError, "just created"):
                volume.provision()
        self.assertIsNone(volume.signature)

    def test_scoped_cleanup_only_selects_worker_not_borrowed_destination(self):
        for drill in (True, False):
            v = V.Destination(Path("/var/tmp/owned"), drill=drill)
            volume = {"Name": v.volume, "Driver": "local", "Labels": {
                cleanup.LABEL: v.owner, V.VOLUME_LABEL: v.key, V.MARKER: v.nonce}}
            c = {"Id": "worker", "Image": "id", "Name": "worker", "Config": {"Image": "id", "Labels": {
                 cleanup.LABEL: v.project, "com.docker.compose.project.config_files": str(v.path)}},
                 "State": {"Status": "exited"}, "Mounts": [{"Name": v.volume, "Type": "volume"}]}
            data = dict(containers=[c], volumes=[volume], images=[], networks=[])
            plan = cleanup.plan_cleanup(data, [v.project], [v.folder], retain_kuma=v.retain)
            self.assertEqual(plan["containers"], ["worker"])
            self.assertEqual(plan["volumes"], [])
            for option in (None, (v.volume, "0" * 32)):
                with self.assertRaises(MaintenanceError):
                    cleanup.plan_cleanup(data, [v.project], [v.folder], retain_kuma=option)
            data["containers"].append(dict(c, Id="new", Config={"Labels": {cleanup.LABEL: "other"}}))
            with self.assertRaises(MaintenanceError):
                cleanup.plan_cleanup(data, [v.project], [v.folder], retain_kuma=v.retain)
