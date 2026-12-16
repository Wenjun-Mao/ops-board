"""Fresh complete-family recovery; no implicit writer, schema or stage operation."""

from pathlib import Path
import shutil
import tarfile

import checkpoints as C
from browser_origin import configure as browser_configure
from common import MaintenanceError, docker_json, run, write_json
from configuration import retarget
from family import load, selected
from recovery_network import preflight
from restore import compose_literals


def prepare(family, checkpoint, *, expected_manifest, subnet, origin, targets=None):
    """Caller holds the maintenance lock and supplies reviewed immutable inputs."""
    checkpoint = Path(checkpoint).resolve()
    manifest = C.validate(checkpoint)
    if not checkpoint.is_relative_to(family.root) or C.sha256(checkpoint / 'manifest.json') != expected_manifest:
        raise MaintenanceError('Recovery predecessor is not the exact retained checkpoint')
    source = load(checkpoint / 'compose.json')
    if source['name'] not in family.registry['projects'].values() or source['name'] == family.project:
        raise MaintenanceError('Recovery source must be a distinct registered actor')
    original = selected(source['name'])
    if any(c['State']['Running'] or c['State']['ExitCode'] != 0 or c['State']['OOMKilled'] for c in original):
        raise MaintenanceError('Predecessor writers must remain held cleanly stopped')
    if (family.folder.exists() or selected(family.project) or
            family.project + '_recovery' in run(['docker', 'network', 'ls', '--format', '{{.Name}}']).split()):
        raise MaintenanceError('Recovery actor must have fresh storage/configuration/network')
    if shutil.disk_usage(family.root).free < 80 * 1024 ** 3:
        raise MaintenanceError('Recovery refuses to consume the retained run capacity reserve')
    allocation = preflight(subnet, required_addresses=17)
    targets = {} if targets is None else targets
    if set(targets) - {'plane-minio', 'plane-mq'}:
        raise MaintenanceError('This recovery adapter changes only separately reviewed storage or broker images')
    ids = {s['image'] for s in source['services'].values()} | set(targets.values())
    images = {i['Id']: i for i in docker_json('image', 'inspect', *sorted(ids))}
    if set(images) != ids or any(i['Architecture'] != 'amd64' or i['Os'] != 'linux' for i in images.values()):
        raise MaintenanceError('Recovery images are not the frozen available linux/amd64 cohort')
    family.folder.mkdir(mode=0o700)
    with tarfile.open(checkpoint / 'config.tar') as archive:
        archive.extractall(family.folder, members=C.safe_tar(checkpoint / 'config.tar'))
    declared = load(family.root / 'declared-baseline.json')
    config = retarget(source, Path(manifest['source_folder']), family.folder, family.project,
                      allocation, targets, declared, images)
    config = browser_configure(config, origin)
    write_json(family.file, compose_literals(config))
    if family.config() != config:
        raise MaintenanceError('Recovery Compose render differs after literal escaping')
    write_json(family.folder / 'recovery-network.json', allocation)
    write_json(family.folder / 'source-images.json', images)
    write_json(family.folder / 'prepared-inputs.json', {'checkpoint': str(checkpoint),
               'source_manifest_sha256': expected_manifest, 'targets': targets, 'origin': origin,
               'no_schema_or_writer_start': True})
    preflight(allocation['subnet'], required_addresses=17)
    proofs = C.import_volumes(config, checkpoint, family.folder, family.registry['helper'])
    write_json(family.folder / 'import.json', {'source_manifest_sha256': expected_manifest, 'volumes': proofs})
    for name in ['database', 'application', 'cache']:
        shutil.copy2(checkpoint / (name + '.json'), family.folder / ('expected-' + name + '.json'))
    family.check_outside()
    return {'all_eleven_volumes_exact': True, 'containers_started': False, 'source_manifest_sha256': expected_manifest}
