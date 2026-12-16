"""Private content/permission authority for Root bind inputs and secret files."""

from pathlib import Path
import stat

from archives import sha256
from root_family import require


def runtime_hashes(config):
    paths = set()
    for service in config['services'].values():
        for mount in service.get('volumes', []):
            if mount['type'] == 'bind':
                require(mount.get('read_only') is True, 'Root runtime input must remain read-only')
                paths.add(Path(mount['source']))
    for secret in config.get('secrets', {}).values():
        require('file' in secret and not secret.get('external'), 'Root secret requires its captured local file')
        paths.add(Path(secret['file']))
    result = {}
    for root in sorted(paths):
        require(root.is_absolute() and root.exists() and not root.is_symlink(), 'Root runtime input is missing or unsafe')
        entries = [root, *sorted(root.rglob('*'))] if root.is_dir() else [root]
        for path in entries:
            require(not path.is_symlink() and (path.is_file() or path.is_dir()), 'Root runtime input has an unsupported entry')
            metadata = path.stat()
            result[str(path)] = {'kind': 'directory' if path.is_dir() else 'file',
                                 'mode': stat.S_IMODE(metadata.st_mode),
                                 'uid': metadata.st_uid, 'gid': metadata.st_gid}
            if path.is_file():
                result[str(path)]['sha256'] = sha256(path)
    return result
