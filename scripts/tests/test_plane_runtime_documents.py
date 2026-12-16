"""Execute native editor/cache probes against model doubles, never browser state."""

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
spec = importlib.util.spec_from_file_location("plane_runtime_documents", ROOT / "stacks/plane/maintenance/runtime/documents.py")
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)
from common import MaintenanceError


class DocumentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.family = mock.Mock()
        self.family.folder = Path(temp.name)
        self.family.actor = "restored"
        self.args = {"page_id": "page-id", "page_name": "Retained page", "text": "saved cafe\u0301 & \u4e2d\u6587",
                     "issue_id": "issue-id", "issue_name": "Edited work item", "label": "after-save"}
        self.html = "<p>saved cafe\u0301 &amp; <strong>\u4e2d\u6587</strong></p>"
        self.binary = b"\x00\xff\x80persisted editor state"
        self.page = types.SimpleNamespace(id="page-id", name=self.args["page_name"],
                                        description_html=self.html, description_binary=memoryview(self.binary))
        self.page_model = mock.Mock()
        self.page_model.objects.get.return_value = self.page
        self.issue_model = mock.Mock()
        self.issue = {"id": "issue-id", "name": self.args["issue_name"]}
        self.issue_model.objects.filter.return_value.values.return_value.first.return_value = self.issue
        self.modules = {"plane.db.models": types.SimpleNamespace(Page=self.page_model, Issue=self.issue_model)}
        self.now = 0
        self.clock = self.patch(D.time, "monotonic", side_effect=lambda: self.now)
        self.sleep = self.patch(D.time, "sleep", side_effect=self.advance)
        self.family.shell.side_effect = self.execute

    def patch(self, target, name, **kwargs):
        patcher = mock.patch.object(target, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def advance(self, seconds):
        self.now += seconds

    def execute(self, script):
        with mock.patch.dict(sys.modules, self.modules), mock.patch("builtins.print") as output:
            exec(script, {})
        return json.loads(output.call_args.args[0])

    def verify(self):
        return D.verify(self.family, **self.args)

    def test_native_html_binary_and_issue_identity_are_persisted_exactly(self):
        result = self.verify()
        self.assertEqual(result, {"id": "page-id", "name": self.args["page_name"], "text": self.args["text"],
                         "html_sha256": hashlib.sha256(self.html.encode()).hexdigest(),
                         "binary_bytes": len(self.binary), "binary_sha256": hashlib.sha256(self.binary).hexdigest(),
                         "issue": self.issue})
        self.page_model.objects.get.assert_called_once_with(pk="page-id")
        self.issue_model.objects.filter.assert_called_once_with(pk="issue-id")
        self.issue_model.objects.filter.return_value.values.assert_called_once_with("id", "name")
        path = self.family.folder / "after-save-document.json"
        self.assertEqual(json.loads(path.read_text()), result)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.family.check_outside.assert_called_once()
        self.sleep.assert_not_called()

    def test_async_save_waits_for_native_readback_not_browser_appearances(self):
        self.page.description_html = "<p>prior persisted text</p>"
        self.family.browser_text = self.args["text"]
        self.family.browser_saved = True
        def save_after_poll(seconds):
            self.advance(seconds)
            if self.now == 4:
                self.page.description_html = self.html
        self.sleep.side_effect = save_after_poll
        self.assertEqual(self.verify()["text"], self.args["text"])
        self.assertEqual(self.family.shell.call_count, 3)
        self.assertEqual(self.sleep.call_args_list, [mock.call(2), mock.call(2)])
        self.assertFalse((self.family.folder / "after-save-document-refusal.json").exists())

    def test_never_persisted_text_is_bounded_and_retains_native_refusal(self):
        self.page.description_html = "<p>old persisted content</p>"
        self.family.browser_text = self.args["text"]
        self.family.browser_saved = True
        with self.assertRaisesRegex(MaintenanceError, "not natively persisted within its bound"):
            self.verify()
        self.assertEqual(self.now, 60)
        self.assertEqual(self.family.shell.call_count, 30)
        self.assertEqual(self.sleep.call_args_list, [mock.call(2)] * 30)
        refused = json.loads((self.family.folder / "after-save-document-refusal.json").read_text())
        self.assertEqual(refused["text"], "old persisted content")
        self.assertFalse((self.family.folder / "after-save-document.json").exists())
        self.family.check_outside.assert_not_called()

    def test_page_name_empty_binary_and_issue_id_name_or_absence_refuse_acceptance(self):
        for change in ["page-name", "binary-none", "binary-empty", "issue-id", "issue-name", "issue-missing"]:
            with self.subTest(change=change):
                self.page.name = self.args["page_name"]
                self.page.description_binary = self.binary
                issue = dict(self.issue)
                if change == "page-name":
                    self.page.name = "different page"
                elif change.startswith("binary"):
                    self.page.description_binary = None if change == "binary-none" else b""
                elif change == "issue-missing":
                    issue = None
                else:
                    issue[change.removeprefix("issue-")] = "different"
                self.issue_model.objects.filter.return_value.values.return_value.first.return_value = issue
                with self.assertRaisesRegex(MaintenanceError, "binary/identity or work-item"):
                    self.verify()
                self.assertFalse((self.family.folder / "after-save-document.json").exists())
        self.family.check_outside.assert_not_called()

    def test_unsafe_label_refused_before_native_read_or_file_write(self):
        for label in ["", "../escape", "with space", "caf\u00e9", "file.json", "a/b", "---"]:
            self.args["label"] = label
            with self.assertRaisesRegex(MaintenanceError, "safe ASCII basename"):
                self.verify()
        self.family.shell.assert_not_called()
        self.assertEqual(list(self.family.folder.iterdir()), [])

    def test_identifiers_are_python_literals_not_executable_interpolation(self):
        self.args["page_id"] = "page'\\\n-id"
        self.args["issue_id"] = "issue'\\\n-id"
        self.page.id = self.args["page_id"]
        self.issue["id"] = self.args["issue_id"]
        self.verify()
        self.page_model.objects.get.assert_called_once_with(pk=self.args["page_id"])
        self.issue_model.objects.filter.assert_called_once_with(pk=self.args["issue_id"])

    def test_native_query_failure_is_not_replaced_by_browser_success(self):
        self.family.shell.side_effect = MaintenanceError("native read failed")
        self.family.browser_saved = True
        with self.assertRaisesRegex(MaintenanceError, "native read failed"):
            self.verify()
        self.sleep.assert_not_called()
        self.assertEqual(list(self.family.folder.iterdir()), [])

    def test_returned_native_page_id_must_match_requested_identity(self):
        self.page.id = "different-page-id"
        with self.assertRaises(MaintenanceError):
            self.verify()

    def test_native_read_completing_after_deadline_is_not_accepted(self):
        def slow_read(script):
            self.now = 61
            return self.execute(script)
        self.family.shell.side_effect = slow_read
        with self.assertRaises(MaintenanceError):
            self.verify()


class NativeCacheTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.family = mock.Mock()
        self.family.folder = Path(temp.name)
        self.family.actor = "restored"
        self.cache = mock.Mock()
        self.cache.get.side_effect = lambda key: self.cache.set.call_args.args[1]
        self.model = types.SimpleNamespace(_meta=types.SimpleNamespace(db_table="django_session"), objects=mock.Mock())
        self.model.objects.count.return_value = 7
        self.store = mock.Mock()
        self.store.return_value.get_model_class.return_value = self.model
        self.engine = "django.contrib.sessions.backends.db"
        self.settings = types.SimpleNamespace(SESSION_ENGINE=self.engine,
                       CACHES={"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache"}},
                       CSRF_TRUSTED_ORIGINS=["http://127.0.0.1:18082"],
                       ATTACHMENT_MIME_TYPES=["text/plain", "image/png"])
        self.modules = {"django.core.cache": types.SimpleNamespace(cache=self.cache),
                        "django.conf": types.SimpleNamespace(settings=self.settings),
                        self.engine: types.SimpleNamespace(SessionStore=self.store)}
        self.family.shell.side_effect = self.execute

    def execute(self, script):
        with mock.patch.dict(sys.modules, self.modules), mock.patch("builtins.print") as output:
            exec(script, {})
        return json.loads(output.call_args.args[0])

    def test_native_cache_exact_write_read_and_sessionstore_registry(self):
        value = D.fresh_cache(self.family)
        key, payload = self.cache.set.call_args.args
        self.assertEqual(key, "ops-board:app142:cache:restored")
        self.assertEqual(payload["actor"], "restored")
        self.assertEqual(payload["purpose"], "fresh Django cache readback")
        self.assertEqual(self.cache.set.call_args.kwargs, {"timeout": 1200})
        self.cache.get.assert_called_once_with(key)
        self.store.assert_called_once_with()
        self.store.return_value.get_model_class.assert_called_once_with()
        self.model.objects.count.assert_called_once_with()
        self.assertEqual(value, {"cache_read_write_exact": True, "backend": self.settings.CACHES["default"]["BACKEND"],
                         "session_engine": self.engine, "session_table": "django_session", "session_rows": 7,
                         "csrf_origins": self.settings.CSRF_TRUSTED_ORIGINS,
                         "html_mime_allowlisted": False, "msdownload_mime_allowlisted": False})
        self.assertEqual(json.loads((self.family.folder / "fresh-django-cache.json").read_text()), value)
        self.family.check_outside.assert_called_once()

    def test_missing_or_changed_native_cache_value_refuses_success_artifact(self):
        for result in [None, {}, {"actor": "other"}]:
            self.cache.get.side_effect = None
            self.cache.get.return_value = result
            with self.assertRaisesRegex(RuntimeError, "Fresh cache write/read failed"):
                D.fresh_cache(self.family)
            self.assertFalse((self.family.folder / "fresh-django-cache.json").exists())
        self.store.assert_not_called()
        self.family.check_outside.assert_not_called()

    def test_session_engine_registry_is_dynamic_not_a_direct_model_import(self):
        engine = "test_native_session_registry"
        self.settings.SESSION_ENGINE = engine
        self.modules[engine] = types.SimpleNamespace(SessionStore=self.store)
        self.model._meta.db_table = "native_session_registry_table"
        result = D.fresh_cache(self.family)
        self.assertEqual(result["session_engine"], engine)
        self.assertEqual(result["session_table"], "native_session_registry_table")

    def test_actor_quotes_are_literal_and_allowlist_measurements_are_native(self):
        self.family.actor = "actor'\\\n-name"
        self.settings.ATTACHMENT_MIME_TYPES += ["text/html", "application/x-msdownload"]
        result = D.fresh_cache(self.family)
        self.assertEqual(self.cache.set.call_args.args[0], "ops-board:app142:cache:" + self.family.actor)
        self.assertEqual(self.cache.set.call_args.args[1]["actor"], self.family.actor)
        self.assertTrue(result["html_mime_allowlisted"])
        self.assertTrue(result["msdownload_mime_allowlisted"])


if __name__ == "__main__":
    unittest.main()
