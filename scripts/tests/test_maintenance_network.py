"""Recovery address admission is read-only, host-local and fail-closed."""

import contextlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "maintenance"))
import cli
import recovery_network as N
import restore
from common import MaintenanceError


def inventory(*subnets):
    return [{"IPAM": {"Config": [{"Subnet": subnet} for subnet in subnets]}}]


class AllocationTests(unittest.TestCase):
    def test_explicit_private_subnet_and_auditable_ipam(self):
        result = N.plan_network({}, inventory("172.17.0.0/16", "fd00::/64"),
                                [{"dst": "default"}, {"dst": "100.64.0.0/10"}], "172.16.243.0/24")
        self.assertEqual(result["source"], "explicit")
        self.assertEqual(result["ipam"]["config"], [{"subnet": "172.16.243.0/24"}])
        self.assertRegex(result["observed_ranges_sha256"], r"^[a-f0-9]{64}$")

    def test_unsafe_or_noncanonical_explicit_ranges_refused(self):
        for value in ["8.8.8.0/24", "100.64.0.0/24", "127.0.0.0/24", "169.254.1.0/24",
                      "0.0.0.0/24", "172.16.0.0/16", "172.16.240.1/24", "fd00::/64", "bad"]:
            with self.subTest(value=value), self.assertRaises(MaintenanceError):
                N.plan_network({}, [], [], value)

    def test_existing_network_and_any_route_overlap_refused(self):
        for values, routes in [(inventory("172.16.0.0/16"), []),
                               ([], [{"dst": "172.16.243.128/25", "table": "other"}]),
                               ([], [{"dst": "172.16.243.5/32", "type": "local"}])]:
            with self.assertRaisesRegex(MaintenanceError, "overlaps"):
                N.plan_network({}, values, routes, "172.16.243.0/24")

    def test_missing_pools_are_not_guessed_from_upstream_defaults(self):
        for info in [{}, {"DefaultAddressPools": None}, {"DefaultAddressPools": []}]:
            with self.assertRaisesRegex(MaintenanceError, "unknown"):
                N.plan_network(info, [], [])

    def test_exhausted_pools_fail_and_explicit_unused_range_can_pass(self):
        info = {"DefaultAddressPools": [{"Base": "172.18.0.0/16", "Size": 24}]}
        values = inventory("172.18.0.0/16")
        with self.assertRaisesRegex(MaintenanceError, "exhausted"):
            N.plan_network(info, values, [])
        self.assertEqual(N.plan_network(info, values, [], "172.16.243.0/24")["source"], "explicit")

    def test_configured_pool_skips_docker_and_route_ranges(self):
        info = {"DefaultAddressPools": [{"Base": "10.42.0.0/16", "Size": 24}]}
        result = N.plan_network(info, inventory("10.42.0.0/17"), [{"dst": "10.42.128.0/24"}])
        self.assertEqual(result["subnet"], "10.42.129.0/24")

    def test_too_small_pool_and_invalid_inventory_refused(self):
        with self.assertRaisesRegex(MaintenanceError, "too small"):
            N.plan_network({"DefaultAddressPools": [{"Base": "10.0.0.0/24", "Size": 30}]}, [], [])
        for pools in [[{"Base": "10.0.0.0/8", "Size": True}], [{"Base": "8.8.8.0/24", "Size": 24}],
                      [{"Base": "10.0.0.0/8", "Size": 7}], [{}]]:
            with self.assertRaises(MaintenanceError):
                N.plan_network({"DefaultAddressPools": pools}, [], [])
        for values, routes in [(None, []), ([{}], []), (inventory("bad"), []), ([], [{}]), ([], None)]:
            with self.assertRaises(MaintenanceError):
                N.plan_network({}, values, routes, "172.16.243.0/24")

    def test_preflight_reads_structured_host_local_inventory_only(self):
        commands = []
        def run(args):
            commands.append(args)
            return "n1\n" if args[:3] == ["docker", "network", "ls"] else json.dumps([{"dst": "default"}])
        def docker(*args):
            if args == ("info",):
                return {"Name": "test-host"}
            if args == ("context", "inspect"):
                return [{"Endpoints": {"docker": {"Host": "unix:///var/run/docker.sock"}}}]
            return inventory("172.17.0.0/16")
        with patch.dict("os.environ", {}, clear=True), patch.object(N.socket, "gethostname", return_value="test-host"), \
             patch.object(N, "run", side_effect=run), patch.object(N, "docker_json", side_effect=docker):
            self.assertEqual(N.preflight("172.16.243.0/24")["subnet"], "172.16.243.0/24")
        self.assertEqual(commands[-1], ["ip", "-json", "-4", "route", "show", "table", "all"])
        self.assertFalse(any("create" in command or "up" in command for command in commands))

    def test_remote_daemon_or_wrong_host_refused_before_route_reads(self):
        for host, daemon in [("tcp://example:2376", "test-host"), ("unix:///socket", "other-host")]:
            with patch.dict("os.environ", {"DOCKER_HOST": host}, clear=True), \
                 patch.object(N.socket, "gethostname", return_value="test-host"), \
                 patch.object(N, "docker_json", return_value={"Name": daemon}), patch.object(N, "run") as run:
                with self.assertRaisesRegex(MaintenanceError, "host-local"):
                    N.preflight("172.16.243.0/24")
                run.assert_not_called()


class RestoreBoundaryTests(unittest.TestCase):
    def test_allocation_refusal_precedes_any_restore_mutation(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "new"
            for dry_run in [True, False]:
                with patch("restore.validate_bundle", return_value={"services": ["uptime-kuma"]}), \
                     patch("restore.validate_target"), patch("restore.run") as run, \
                     patch("restore.network_preflight", side_effect=MaintenanceError("address pools exhausted")):
                    with self.assertRaisesRegex(MaintenanceError, "exhausted"):
                        restore.restore(Path(folder) / "bundle", target, "ops-board-rehearsal-n", "uptime-kuma", "root", 70, dry_run=dry_run)
                    run.assert_not_called()
                    self.assertFalse(target.exists())

    def test_dry_run_validates_without_importing_or_starting(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("restore.validate_bundle", return_value={"services": ["uptime-kuma"]}), \
                 patch("restore.validate_target"), patch("restore.run") as run, \
                 patch("restore.network_preflight", return_value={"subnet": "172.16.243.0/24"}) as network:
                restore.restore(Path(folder) / "bundle", Path(folder) / "new", "ops-board-rehearsal-n", "uptime-kuma", "root", 70, dry_run=True, recovery_subnet="172.16.243.0/24")
                network.assert_called_once_with("172.16.243.0/24", required_addresses=5)
                run.assert_not_called()

    def test_cli_option_is_restore_only(self):
        with patch("sys.argv", ["cli.py", "verify", "--recovery-subnet", "172.16.243.0/24"]), patch("cli.Deployment") as deployment:
            with self.assertRaisesRegex(MaintenanceError, "only"):
                cli.main()
            deployment.assert_not_called()


if __name__ == "__main__":
    unittest.main()
