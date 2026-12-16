"""Structured native rows must preserve JSON escaping and migration history."""

import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/maintenance"))
spec = importlib.util.spec_from_file_location("plane_runtime_database", ROOT / "stacks/plane/maintenance/runtime/database.py")
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)


class DatabaseTests(unittest.TestCase):
    def test_structured_json_preserves_backslashes_newlines_quotes_and_unicode(self):
        value = {"id": "one", "body": 'path\\file\n"quoted" \u00e9', "nested": {"binary": "\\x00"}}
        with mock.patch.object(D, "sql", side_effect=[json.dumps([{"tablename": "items"}]),
                                                       json.dumps([{"row": value}])]) as sql:
            self.assertEqual(D.rows("owned-db"), {"items": [value]})
        query = sql.call_args.args[1]
        self.assertIn("SET TIME ZONE 'UTC'", query)
        self.assertIn('SELECT to_jsonb(t) AS row FROM public."items"', query)
        self.assertNotIn("COPY", query)

    def test_new_columns_and_migration_entries_do_not_erase_old_data(self):
        old = {"items": [{"id": "one", "value": "old"}],
               "django_migrations": [{"id": 1, "app": "db", "name": "one"}]}
        new = {"items": [{"id": "one", "value": "old", "added": None}],
               "django_migrations": [{"id": 1, "app": "db", "name": "one"},
                                     {"id": 2, "app": "db", "name": "two"}]}
        self.assertEqual(D.preserved_rows(old, new), {})
        new["items"][0]["value"] = "changed"
        self.assertEqual(D.preserved_rows(old, new), {"items": "prior row values/count changed"})
        del new["items"][0]["value"]
        self.assertEqual(D.preserved_rows(old, new), {"items": "prior columns removed"})


if __name__ == "__main__":
    unittest.main()
