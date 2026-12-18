"""Logical capture and deterministic, socket-only MariaDB restore checks."""

import hashlib
import re
import tempfile

from archives import sha256
from common import run
from kuma_bundle import require, telegram

LIVE_SOCKET = "/app/data/run/mariadb.sock"
TEST_SOCKET = "/tmp/kuma.sock"
TABLES = frozenset("""
api_key docker_host domain_expiry group heartbeat incident knex_migrations knex_migrations_lock
maintenance maintenance_status_page monitor monitor_group monitor_maintenance monitor_notification
monitor_tag monitor_tls_info notification notification_sent_history proxy remote_browser setting
stat_daily stat_hourly stat_minutely status_page status_page_cname tag user
""".split())
# Polling updates counters, TLS observations and time series while a dump is running.
CONFIG_TABLES = ("user", "monitor", "monitor_notification", "notification", "setting",
                 "status_page", "monitor_group", "group", "knex_migrations")
SCHEMA = """
SELECT table_name, engine, table_type FROM information_schema.tables
WHERE table_schema=DATABASE() ORDER BY table_name;
"""
PRECHECK = """
SELECT VERSION(), @@character_set_database, @@collation_database,
(SELECT COUNT(*) FROM information_schema.triggers WHERE trigger_schema=DATABASE()),
(SELECT COUNT(*) FROM mysql.event WHERE db=DATABASE()),
(SELECT COUNT(*) FROM information_schema.routines WHERE routine_schema=DATABASE());
"""
COUNTS = """
SELECT (SELECT COUNT(*) FROM monitor), (SELECT COUNT(*) FROM `user`),
(SELECT COUNT(*) FROM heartbeat), (SELECT COUNT(*) FROM monitor_notification),
(SELECT COALESCE(MAX(id),0) FROM heartbeat);
"""
DUMP = ["--single-transaction", "--quick", "--skip-lock-tables", "--skip-add-locks",
        "--skip-comments", "--skip-dump-date", "--order-by-primary", "--hex-blob",
        "--skip-triggers", "--skip-add-drop-table", "--default-character-set=utf8mb4"]


class Database:
    def __init__(self, identity, timeout, *, isolated=False, embedded=False):
        require(not embedded or isolated, "Private loader requires an isolated socket")
        self.identity, self.timeout, self.isolated = identity, timeout, isolated
        self.connection = ["--no-defaults", "--protocol=socket",
                           "--socket=" + (TEST_SOCKET if isolated else LIVE_SOCKET),
                           "--user=" + ("mysql" if isolated and not embedded else "root")]

    def query(self, sql):
        return run(["docker", "exec", self.identity, "mariadb", *self.connection,
                    "--batch", "--skip-column-names", "--raw", "kuma", "--execute", sql],
                   timeout=self.timeout).splitlines()

    def export(self, output, *, settings_only=False):
        selection = (["--no-create-info", "kuma", *CONFIG_TABLES] if settings_only
                     else ["--databases", "kuma"])
        run(["docker", "exec", self.identity, "mariadb-dump", *self.connection, *DUMP, *selection],
            timeout=self.timeout, output=output)
        require(output.tell() > 0, "Empty MariaDB export")

    def settings_hash(self, folder):
        with tempfile.TemporaryFile(dir=folder) as stream:
            self.export(stream, settings_only=True)
            return file_hash(stream)

    def check_contract(self):
        # information_schema.events is unavailable when the verifier disables scheduling.
        version, *contract = self.query(PRECHECK)[0].split("\t")
        require(re.fullmatch(r"10\.11\.14-MariaDB[-+a-zA-Z0-9.]*", version)
                and contract == ["utf8mb4", "utf8mb4_general_ci", "0", "0", "0"],
                "Review changed MariaDB version, collation or server-side objects")
        require(sorted(self.query(SCHEMA)) == sorted(name + "\tInnoDB\tBASE TABLE" for name in TABLES),
                "Expected only the known transactional Kuma tables; backup refused")
        return version

    def inspect(self, folder):
        version = self.check_contract()
        monitors, users, beats, bindings, last_id = map(int, self.query(COUNTS)[0].split("\t"))
        require(monitors > 0 and users > 0 and beats > 0 and last_id > 0, "Missing Kuma accounts, monitors or history")
        return {"mariadb": version, "tables": len(TABLES), "monitors": monitors, "users": users,
                "heartbeats": beats, "last_heartbeat": last_id, "bindings": bindings,
                "fingerprint": self.settings_hash(folder)}

    def check_telegram(self, folder):
        require(self.isolated, "Check archived credentials only on the isolated database")
        pair, owner = telegram(folder)
        # Compare digests in memory. Never put private values in argv, logs or the manifest.
        rows = self.query("""
            SELECT id, SHA2(name,256),
                   SHA2(JSON_UNQUOTE(JSON_EXTRACT(config,'$.telegramBotToken')),256),
                   SHA2(JSON_UNQUOTE(JSON_EXTRACT(config,'$.telegramChatID')),256)
            FROM notification WHERE JSON_UNQUOTE(JSON_EXTRACT(config,'$.type'))='telegram'
        """)
        if not rows and owner is None:
            return
        require(owner and pair and len(rows) == 1, "Archived Telegram files and provider count disagree")
        expected = [hashlib.sha256(str(value).encode()).hexdigest()
                    for value in (owner["name"], pair["bot_token"], pair["chat_id"])]
        require(rows[0].split("\t") == [str(owner["id"]), *expected],
                "Archived Telegram credentials do not match restored provider")

    def restore(self, source):
        require(self.isolated, "Refusing import into a live database")
        with source.open("rb") as incoming:
            run(["docker", "exec", "-i", self.identity, "mariadb", *self.connection,
                 "--binary-mode", "--local-infile=0"], input_file=incoming, timeout=self.timeout)
        quoted = ", ".join(f"`{name}`" for name in sorted(TABLES))
        rows = self.query(f"CHECK TABLE {quoted} EXTENDED")
        require(sorted(rows) == sorted(f"kuma.{name}\tcheck\tstatus\tOK" for name in TABLES),
                "A restored Kuma table failed integrity checks")
        self.check_telegram(source.parent)
        # The same image, dump options and primary-key order make the entire round trip comparable.
        with tempfile.TemporaryFile(dir=source.parent) as stream:
            self.export(stream)
            require(file_hash(stream) == sha256(source), "Restored database did not reproduce the captured SQL")
        return self.inspect(source.parent)


def file_hash(stream):
    digest = hashlib.sha256()
    stream.seek(0)
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def consistent(before, after, restored):
    fixed = set(before) - {"heartbeats", "last_heartbeat"}
    require(before.keys() == after.keys() == restored.keys()
            and all(before[k] == after[k] == restored[k] for k in fixed),
            "Kuma settings changed or restored configuration differs from source")
    require(before["last_heartbeat"] <= restored["last_heartbeat"] <= after["last_heartbeat"],
            "Restored history is outside the captured heartbeat range")
