"""Render a fresh ARM environment without reading an old deployment's secrets."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import tarfile
from urllib.request import urlopen

from arm_host import identity, require
from arm_images import PINS, reference
from common import MaintenanceError

HISTOGRAM = "https://github.com/SigNoz/signoz/releases/download/histogram-quantile%2Fv0.0.1/histogram-quantile_linux_arm64.tar.gz"
ARCHIVE_SHA = "e5605ebffa82a450ebbcdf6cf19dad546e1e40d52dbf3e03cfd2d2d5b7394211"
HELPER_SHA = "a52455dc7f2b1894d7c4e45d43112d12558e7191e6023d2b20ea8442fec77562"
HELPER = "stacks/signoz/runtime/arm64/histogramQuantile"
HOMEPAGE = "stacks/homepage/runtime/arm64"
MODE = "tailnet-arm64"
FILES = "compose.yaml:compose.arm64.yaml"


def unpack_helper(archive):
    require(sha256(archive).hexdigest() == ARCHIVE_SHA, "Histogram archive checksum mismatch")
    with tarfile.open(fileobj=BytesIO(archive), mode="r:gz") as source:
        entry = source.getmember("histogram-quantile")
        require(entry.isfile() and entry.size < 32 * 1024**2, "Unexpected histogram member")
        data = source.extractfile(entry).read()
    require(sha256(data).hexdigest() == HELPER_SHA and data[:4] == b"\x7fELF"
            and data[18:20] == b"\xb7\x00", "Not the approved ARM64 histogram executable")
    return data


def fetch_helper():
    with urlopen(HISTOGRAM, timeout=60) as response:
        return unpack_helper(response.read(16 * 1024**2))


def sealed_backend(root, output):
    result = json.loads((output / "result.json").read_bytes())
    patch = root / "stacks/plane/maintenance/backend-patch"
    sources = {name: sha256((patch / name).read_bytes()).hexdigest()
               for name in ("Dockerfile", "apply_patch.py", "check_patch.py", "build_backend.py")}
    require(result["architecture"] == "arm64" and result["base"] == reference("plane-backend")
            and result["base_image_id"] == PINS["plane-backend"]["id"] and result["sources"] == sources
            and all(result[k] is True for k in ("passed", "runtime_config_preserved",
                                               "base_layers_preserved", "shipped_source_tests_in_build_passed")),
            "Build report does not match the native backend sources and checks")
    return result["image_id"]


def render(template, replacements):
    pending = replacements.copy()
    lines = []
    for line in template.read_text().splitlines():
        key, sep, _ = line.partition("=")
        if sep and key in pending:
            line = f"{key}={pending.pop(key)}"
        lines.append(line)
    lines.extend(f"{k}={v}" for k, v in pending.items())
    return ("\n".join(lines) + "\n").encode()


def homepage_files(root):
    try:
        import yaml
    except ImportError as error:
        raise MaintenanceError("Preparing Homepage requires PyYAML") from error
    files = {}
    for name in ("bookmarks", "settings", "services", "widgets"):
        path = root / f"stacks/homepage/config/{name}.yaml"
        data = path.read_bytes()
        if name in ("services", "settings"):
            doc = yaml.safe_load(data)
            if name == "services":
                doc = [group for group in doc if "Onboarding Playground" not in group]
            else:
                doc["layout"].pop("Onboarding Playground", None)
            data = yaml.safe_dump(doc, sort_keys=False).encode()
        files[f"{HOMEPAGE}/{path.name}"] = data
    return files


def files(root, host, ip, mount, state, backend):
    identity(host, ip)
    values = {
        "OPS_BOARD_MODE": MODE, "COMPOSE_FILE": FILES,
        "OPS_BOARD_TAILNET_IP": ip, "OPS_BOARD_TAILSCALE_HOSTNAME": host,
        "OPS_BOARD_DATA_MOUNT": str(mount), "OPS_BOARD_BACKUP_ROOT": str(state / "backups"),
        "OPS_BOARD_MAINTENANCE_LOCK": str(state / "maintenance.lock"),
        "PLANE_BACKEND_IMAGE": backend, "PLANE_RABBITMQ_HOSTNAME": "plane-mq", "OPS_BOARD_PROXY_REPLICAS": 0,
        "HOMEPAGE_PORT": 3002, "HOMEPAGE_PUBLIC_URL": f"http://{host}:3002",
        "HOMEPAGE_ALLOWED_HOSTS": f"{host}:3002,{ip}:3002,homepage:3000",
        "SIGNOZ_PUBLIC_URL": f"http://{host}:8080", "SIGNOZ_INTERNAL_URL": "http://signoz:8080",
        "UPTIME_KUMA_PUBLIC_URL": f"http://{host}:3001", "UPTIME_KUMA_INTERNAL_URL": "http://uptime-kuma:3001",
        "UPTIME_KUMA_ADMIN_USERNAME": "", "UPTIME_KUMA_NETWORK": "frontends",
        "OPS_BOARD_KUMA_RESTORE_ONLY": "true",
        "PLANE_PUBLIC_URL": f"http://{host}:8082", "PLANE_WEB_URL": f"http://{host}:8082",
        "PLANE_STORAGE_IMAGE": reference("plane-minio"),
    }
    passwords = {name: secrets.token_hex(32) for name in
                 ("plane_secret_key", "plane_postgres_password", "plane_rabbitmq_password",
                  "plane_minio_password", "signoz_jwt_secret")}
    db, mq = passwords["plane_postgres_password"], passwords["plane_rabbitmq_password"]
    plane = {
        "APP_DOMAIN": host, "PLANE_BACKEND_IMAGE": backend, "PLANE_RABBITMQ_HOSTNAME": "plane-mq",
        "OPS_BOARD_PROXY_REPLICAS": 0, "WEB_URL": values["PLANE_WEB_URL"],
        "PLANE_STORAGE_IMAGE": values["PLANE_STORAGE_IMAGE"],
        "CORS_ALLOWED_ORIGINS": values["PLANE_WEB_URL"], "POSTGRES_PASSWORD": db,
        "DATABASE_URL": f"postgresql://plane:{db}@plane-db/plane",
        "RABBITMQ_PASSWORD": mq, "AMQP_URL": f"amqp://plane:{mq}@plane-mq:5672/plane",
        "SECRET_KEY": passwords["plane_secret_key"], "LIVE_SERVER_SECRET_KEY": secrets.token_hex(32),
        "AWS_ACCESS_KEY_ID": secrets.token_hex(10), "AWS_SECRET_ACCESS_KEY": passwords["plane_minio_password"],
    }
    return {
        **homepage_files(root),
        **{f"secrets/{k}": v.encode() for k, v in passwords.items()},
        "stacks/plane/plane.env": render(root / "stacks/plane/plane.env.example", plane),
        ".env": render(root / ".env.example", values),
    }


def fresh(root):
    for relative in (".env", "stacks/plane/plane.env", HOMEPAGE, Path(HELPER).parent):
        path = root / relative
        require(path.resolve() == path and not os.path.lexists(path),
                "ARM preparation requires a fresh checkout without generated files")
    folder = root / "secrets"
    require(folder.resolve() == folder and (not folder.exists() or
            all(p.name == ".gitignore" for p in folder.iterdir())), "Existing secrets must not be replaced")


def initialize(root, host, ip, mount, state, backend):
    fresh(root)
    inputs = files(root, host, ip, mount, state, backend)
    helper = fetch_helper()
    # Git may have created this directory under a group-writable umask.
    (root / "secrets").mkdir(mode=0o700, exist_ok=True)
    (root / "secrets").chmod(0o700)
    # The root .env is the completion marker. Never overwrite a pre-existing identity.
    created = []
    try:
        for relative, data in {HELPER: helper, **inputs}.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                created.append(path)
                stream.write(data)
            path.chmod(0o755 if relative == HELPER else 0o600)
        (root / HELPER).parent.chmod(0o755)
    except BaseException:
        for path in reversed(created):
            path.unlink()
        raise
