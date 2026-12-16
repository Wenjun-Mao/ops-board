"""Approved cookie binding and genuine restored auth proof; no browser mutation."""

import copy
import hashlib
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
sys.path.insert(0, str(ROOT / "stacks/plane/maintenance/runtime"))
import root_session as R
from common import MaintenanceError


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.key = "existing-real-session"
        self.record = {"sourceOrigin": "http://hp-15:8082", "allowedOrigins": ["http://localhost:18100"],
                       "cookies": [{"name": name, "value": self.key if name == "session-id" else "csrf",
                           "domain": "hp-15", "path": "/", "secure": False, "httpOnly": name == "session-id"}
                                   for name in ["session-id", "csrftoken"]]}
        self.expected = {"cookie_name": "session-id", "session_sha256": hashlib.sha256(self.key.encode()).hexdigest(),
                         "user_id": "existing-owner", "native_exists_and_matches": True}

    def test_exact_source_session_and_destination_only(self):
        original = copy.deepcopy(self.record)
        self.assertEqual(R.binding(self.record, "http://localhost:18100", self.expected), (self.key, "existing-owner"))
        self.assertEqual(self.record, original)
        for origin in ["http://hp-15:8082", "http://localhost:18082", "http://localhost:18102", "http://localhost:18100/"]:
            with self.assertRaises(MaintenanceError):
                R.binding(self.record, origin, self.expected)

    def test_security_partition_identity_and_incomplete_records_refuse(self):
        for mutation in [lambda r: r["cookies"][0].update(secure=True),
                         lambda r: r["cookies"][0].update(httpOnly=False),
                         lambda r: r["cookies"][0].update(domain="elsewhere"),
                         lambda r: r["cookies"][0].update(partitionKey={}),
                         lambda r: r["cookies"][0].update(value="manufactured"),
                         lambda r: r["cookies"].pop(), lambda r: r.update(sourceOrigin="http://localhost:18082")]:
            record = copy.deepcopy(self.record)
            mutation(record)
            with self.assertRaises(MaintenanceError):
                R.binding(record, "http://localhost:18100", self.expected)

    def test_every_native_auth_condition_must_pass_before_cookie_use(self):
        fields = {"same_session_exists", "same_existing_user", "user_active", "backend_configured", "auth_hash_matches", "expiry_future"}
        family = mock.Mock(project="ops-board-rehearsal-cold", folder=Path("/private/run/cold"))
        family.config.return_value = {"services": {"api": {"environment": {"WEB_URL": "http://localhost:18100"}}}}
        with mock.patch.object(R.root_checkpoint, "approved_source", return_value=("a" * 64, {"foundation_manifest_sha256": "b" * 64})), \
             mock.patch.object(R, "load", return_value=self.expected), mock.patch.object(R, "write_json") as write:
            for field in fields:
                family.shell.return_value = {k: k != field for k in fields}
                with self.assertRaises(MaintenanceError):
                    R.prove(family, Path("/private/run/source"), self.record, origin="http://localhost:18100")
            write.assert_not_called()
            family.shell.return_value = {k: True for k in fields}
            result = R.prove(family, Path("/private/run/source"), self.record, origin="http://localhost:18100")
        self.assertFalse(result["new_session_created"])
        self.assertFalse(result["fresh_password_login_proved"])
        self.assertNotIn(self.key, str(result))
        self.assertNotIn(".save(", family.shell.call_args.args[0])
        family.compose.assert_not_called()


if __name__ == "__main__":
    unittest.main()
