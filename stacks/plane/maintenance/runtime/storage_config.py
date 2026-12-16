"""Parse native mcli's private textual export, not a secret-safe report.

Raw success/base64 records remain evidence. The server emits inactive defaults
and environment annotations as comments; caller separately checks captured env.
All active declarations and values remain exact, with unique subsystem/field IDs.
"""

import base64
import re
import shlex

from common import MaintenanceError


def active(record):
    try:
        if set(record) != {'status', 'value'} or record['status'] != 'success':
            raise ValueError('Invalid native export')
        text = base64.b64decode(record['value'], validate=True).decode('utf-8')
        result = {}
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            tokens = shlex.split(line)
            name = tokens[0]
            if (not re.fullmatch(r'[a-z][a-z0-9_]*(?::[A-Za-z0-9_-]+)?', name)
                    or name in result or len(tokens) < 2):
                raise ValueError('Invalid or duplicate subsystem')
            fields = {}
            for token in tokens[1:]:
                key, separator, value = token.partition('=')
                if not separator or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', key) or key in fields:
                    raise ValueError('Invalid or duplicate field')
                fields[key] = value
            result[name] = fields
        if not result:
            raise ValueError('Empty active configuration')
        return result
    except (ValueError, TypeError, KeyError, UnicodeError):
        raise MaintenanceError('Native private storage config export is unsupported') from None
