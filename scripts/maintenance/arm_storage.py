"""Storage budget for this stack only. Never delete or count reclaimable disk."""

from decimal import Decimal
import re
from xml.etree import ElementTree

from arm_host import GIB, TARGET, require
from arm_images import PINS
from common import docker_json, run

MIB = 1024**2


def size(value):
    # Docker system df -v reports rounded SI units even in JSON.
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([kMGT]?)B", str(value))
    require(match, "Unknown Docker volume size; check the disk budget manually")
    return int(Decimal(match[1]) * 1000 ** ["", "k", "M", "G", "T"].index(match[2]))


def usage(root, state, config, images):
    # Include upstream layers once via the derived image. Other shared layers
    # are intentionally counted per image as a conservative planning estimate.
    image_bytes = sum(i["Size"] for i in images if i["Id"] != PINS["plane-backend"]["id"])
    names = {v["name"] for v in config["volumes"].values()}
    summary = docker_json("system", "df", "-v", "--format", "json", timeout=120)
    volumes = sum(size(v["Size"]) for v in summary["Volumes"] or [] if v["Name"] in names)
    ids = run(["docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=ops-board"]).split()
    layers = sum(c["SizeRw"] for c in docker_json("inspect", "--size", *ids)) if ids else 0
    local = sum(int(run(["du", "-sb", str(p)]).split()[0]) for p in (root, state) if p.exists())
    # Reserve the whole Docker rotation allowance, ClickHouse's two streams
    # (active + three rotated files) and Plane's four 1 MiB x (1+5) files.
    logs = (len(config["services"]) * 30 + 2 * 40 + 4 * 6) * MIB
    return {"images": image_bytes, "volumes": volumes, "writable": layers, "checkout+state": local, "logs": logs}


def report(root, state, config, images):
    values = usage(root, state, config, images)
    total = sum(values.values())
    print("Estimated MiB: " + ", ".join(f"{k}={n/MIB:.1f}" for k, n in values.items()))
    print(f"Budget estimate: {total/GIB:.2f} / 12 GiB. Not a quota; shared build cache is separate.")
    require(total <= TARGET, "Review ARM stack storage: projected use exceeds 12 GiB")
    return total


def check_diagnostics(identity):
    sql = ("SELECT name, partition_key, engine_full FROM system.tables WHERE database='system' "
           "AND endsWith(name, '_log') AND engine='MergeTree'")
    rows = run(["docker", "exec", identity, "clickhouse-client", "--query", sql]).splitlines()
    expected = {"query_log", "trace_log", "query_thread_log", "query_views_log", "part_log",
                "metric_log", "asynchronous_metric_log", "opentelemetry_span_log", "crash_log",
                "processors_profile_log"}
    # Some tables (notably crash_log) are created lazily. Do not FLUSH LOGS
    # just to materialize them in a passive readiness check.
    effective = run(["docker", "exec", identity, "cat", "/var/lib/clickhouse/preprocessed_configs/config.xml"])
    root = ElementTree.fromstring(effective)
    require(root.findtext("logger/size") == "10M" and root.findtext("logger/count") == "3",
            "ClickHouse file log rotation differs")
    for name in expected - {"opentelemetry_span_log"}:
        require(root.findtext(f"{name}/partition_by") == "event_date"
                and root.findtext(f"{name}/ttl") == "event_date + INTERVAL 7 DAY DELETE",
                f"Expected a daily partition and seven-day expiry for system.{name}")
    engine = " ".join(root.findtext("opentelemetry_span_log/engine", "").split())
    require("PARTITION BY finish_date" in engine and "TTL finish_date + INTERVAL 7 DAY DELETE" in engine,
            "Expected seven-day span log expiry")
    seen = set()
    for row in rows:
        name, partition, ddl = row.split("\t")
        seen.add(name)
        col = "finish_date" if name == "opentelemetry_span_log" else "event_date"
        require(partition == col and f"TTL {col} + toIntervalDay(7)" in ddl,
                f"Review ARM system.{name} partitioning or expiry")
        if name == "metric_log":
            require(all(setting in ddl for setting in (
                "enable_vertical_merge_algorithm = 1", "vertical_merge_algorithm_min_rows_to_activate = 0",
                "vertical_merge_algorithm_min_bytes_to_activate = 0")), "Missing metric_log merge protections")
    require({"metric_log", "query_log"} <= seen <= expected, "Review ClickHouse diagnostic tables")
    print(f"ClickHouse: ten TTL policies, {len(seen)} initialized logs and metric merge settings verified.")
