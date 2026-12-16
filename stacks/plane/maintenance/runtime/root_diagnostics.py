"""Best-effort private failure evidence, never argv or a new exception chain."""

import json
import os
from pathlib import Path
import traceback


def private_failure(folder, name, error):
    try:
        if Path(name).name != name or not name.endswith('.json'):
            return False
        cause = error.__cause__ or error
        def text(value):
            return value.decode(errors='replace') if isinstance(value, bytes) else value if isinstance(value, str) else ''
        record = {'error_type': type(error).__name__, 'returncode': getattr(cause, 'returncode', None),
                  'stdout': text(getattr(cause, 'stdout', None)), 'stderr': text(getattr(cause, 'stderr', None)),
                  'frames': [{'file': frame.filename, 'line': frame.lineno, 'function': frame.name}
                             for frame in traceback.extract_tb(error.__traceback__)],
                  'automatic_retry': False}
        path = Path(folder) / name
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as output:
            output.write(json.dumps(record).encode())
            output.flush()
            os.fsync(output.fileno())
        return True
    except Exception:
        return False
