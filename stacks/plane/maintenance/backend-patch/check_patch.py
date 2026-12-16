"""Exercise the real patched handler body with isolated persistence/signing fakes."""

import ast
import importlib.util
import os
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
import uuid

HERE = Path(__file__).parent
spec = importlib.util.spec_from_file_location("plane_upload_patch", HERE / "apply_patch.py")
P = importlib.util.module_from_spec(spec)
spec.loader.exec_module(P)


def function(source, class_name, name, namespace):
    module = ast.parse(source)
    entries = next(n.body for n in module.body if isinstance(n, ast.ClassDef) and n.name == class_name) if class_name else module.body
    target = next(n for n in entries if isinstance(n, ast.FunctionDef) and n.name == name)
    target.decorator_list = []
    code = ast.fix_missing_locations(ast.Module(body=[target], type_ignores=[]))
    exec(compile(code, "frozen-upstream-handler", "exec"), namespace)
    return namespace[name]


class UploadPatchTests(unittest.TestCase):
    source_path = HERE / "fixtures/attachment-v1.4.2.py"
    validator_path = HERE / "fixtures/path-validator-v1.4.2.py"

    def setUp(self):
        original = self.source_path.read_text()
        patched = P.patch_text(original)
        sanitizer = function(self.validator_path.read_text(), None, "sanitize_filename", {"os": os})
        self.created = Mock(return_value=SimpleNamespace(id=uuid.uuid4(), asset_url="http://fixture/asset"))
        self.signed = Mock(return_value={"fields": {"Content-Type": "fixture"}})
        self.settings = SimpleNamespace(FILE_SIZE_LIMIT=100, ATTACHMENT_MIME_TYPES=["text/plain", "image/png", "application/octet-stream"])
        namespace = {
            "sanitize_filename": sanitizer, "PurePosixPath": PurePosixPath, "settings": self.settings,
            "Response": lambda data, status: SimpleNamespace(data=data, status_code=status),
            "status": SimpleNamespace(HTTP_400_BAD_REQUEST=400, HTTP_200_OK=200),
            "Workspace": SimpleNamespace(objects=SimpleNamespace(get=Mock(return_value=SimpleNamespace(id=uuid.uuid4())))),
            "FileAsset": SimpleNamespace(objects=SimpleNamespace(create=self.created),
                                         EntityTypeContext=SimpleNamespace(ISSUE_ATTACHMENT="ISSUE_ATTACHMENT")),
            "S3Storage": lambda request: SimpleNamespace(generate_presigned_post=self.signed),
            "IssueAttachmentSerializer": lambda asset: SimpleNamespace(data={"id": str(asset.id)}),
            "uuid": uuid,
        }
        self.post = function(patched, "IssueAttachmentV2Endpoint", "post", namespace)

    def request(self, data):
        return self.post(SimpleNamespace(), SimpleNamespace(data=data, user=SimpleNamespace(id="fixture")), "workspace", "project", "issue")

    def reject(self, data):
        response = self.request(data)
        self.assertEqual(response.status_code, 400)
        self.created.assert_not_called()
        self.signed.assert_not_called()

    def test_safe_text_empty_mime_normalizes_persistence_and_signing_together(self):
        for name in ["document.txt", "document.TXT", "space name.txt", "caf\u00e9 \u4e2d\u6587.txt"]:
            with self.subTest(name=name):
                self.assertEqual(self.request({"name": name, "type": "", "size": 12}).status_code, 200)
                self.assertEqual(self.created.call_args.kwargs["attributes"], {"name": name, "type": "text/plain", "size": 12})
                self.assertEqual(self.signed.call_args.kwargs["file_type"], "text/plain")
                self.assertTrue(self.signed.call_args.kwargs["object_name"].endswith("-" + name))

    def test_explicit_allowed_types_are_not_reinterpreted(self):
        for mime in ["text/plain", "image/png", "application/octet-stream"]:
            self.assertEqual(self.request({"name": "document.txt", "type": mime, "size": 3}).status_code, 200)
            self.assertEqual(self.created.call_args.kwargs["attributes"]["type"], mime)
            self.assertEqual(self.signed.call_args.kwargs["file_type"], mime)

    def test_missing_or_nonempty_invalid_types_do_not_fallback(self):
        cases = [{"name": "file.txt"}] + [{"name": "file.txt", "type": value} for value in
                 [None, False, 0, 1, [], {}, " ", "text/html", "application/x-msdownload"]]
        for data in cases:
            with self.subTest(data=data):
                self.reject(data)

    def test_other_extensions_cannot_gain_binary_fallback(self):
        for name in ["file.png", "file.html", "file.exe", "file.txt.exe", "file.unknown", "file", ".txt"]:
            with self.subTest(name=name):
                self.reject({"name": name, "type": ""})

    def test_sanitization_cannot_manufacture_eligible_text_name(self):
        for name in [None, False, 1, [], {}, "", ".hidden.txt", "../file.txt", "dir/file.txt",
                     "dir\\file.txt", "file\x00.txt", "file\x7f.txt", " file.txt", "file.txt "]:
            with self.subTest(name=name):
                self.reject({"name": name, "type": ""})

    def test_removing_text_plain_from_allowlist_still_denies(self):
        self.settings.ATTACHMENT_MIME_TYPES.remove("text/plain")
        self.reject({"name": "file.txt", "type": ""})

    def test_existing_declared_size_clamp_is_preserved(self):
        self.assertEqual(self.request({"name": "file.txt", "type": "", "size": 500}).status_code, 200)
        self.assertEqual(self.created.call_args.kwargs["attributes"]["size"], 100)
        self.assertEqual(self.signed.call_args.kwargs["file_size"], 100)

    def test_source_drift_is_rejected_not_patched_heuristically(self):
        with self.assertRaisesRegex(ValueError, "differs"):
            P.patch_text(self.source_path.read_text() + "\n")


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3:
        UploadPatchTests.source_path = Path(sys.argv[1])
        UploadPatchTests.validator_path = Path(sys.argv[2])
        sys.argv = sys.argv[:1]
    unittest.main(verbosity=2)
