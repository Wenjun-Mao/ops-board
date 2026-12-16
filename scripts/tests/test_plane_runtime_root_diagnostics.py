"""Evidence storage must not create another exception path or save argv."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from test_plane_runtime_root_stage_fixtures import R
import root_diagnostics as C


class DiagnosticTests(unittest.TestCase):
    def error(self):
        return subprocess.CalledProcessError(1, ['secret=not-evidence'],
                                            output=b'private output', stderr=b'private error')

    def test_private_record_contains_no_argv_and_never_overwrites_previous_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(C.private_failure(folder, 'failure.json', self.error()))
            path = Path(folder) / 'failure.json'
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            value = json.loads(path.read_text())
            self.assertEqual(value['stderr'], 'private error')
            self.assertNotIn('not-evidence', path.read_text())
            self.assertFalse(C.private_failure(folder, 'failure.json', self.error()))
            self.assertFalse(C.private_failure(folder, '../outside.json', self.error()))

    def test_open_write_flush_and_close_failures_are_best_effort_without_raising(self):
        with mock.patch.object(C.os, 'open', side_effect=OSError('ENOSPC')):
            self.assertFalse(C.private_failure('/unused', 'failure.json', self.error()))
        for stage in ['write', 'flush', 'close']:
            context = mock.MagicMock()
            output = context.__enter__.return_value
            if stage == 'close':
                context.__exit__.side_effect = OSError('close failure')
            else:
                getattr(output, stage).side_effect = OSError(stage + ' failure')
            with self.subTest(stage=stage), mock.patch.object(C.os, 'open', return_value=100), \
                 mock.patch.object(C.os, 'fdopen', return_value=context), mock.patch.object(C.os, 'fsync'):
                self.assertFalse(C.private_failure('/unused', 'failure.json', self.error()))


if __name__ == '__main__':
    unittest.main()
