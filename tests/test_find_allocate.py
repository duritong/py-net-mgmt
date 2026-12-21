import os
import unittest

from src.net_mgmt.core import Network


class TestFindOrAllocate(unittest.TestCase):
    def setUp(self):
        self.network = Network(name="test", cidr="10.0.0.0/24")
        self.network.add_reservation(id="pool1", cidr="10.0.0.10-10.0.0.20", comment="First Pool", allocatable=True)
        self.network.add_reservation(id="pool2", cidr="10.0.0.30-10.0.0.40", comment="Second Pool", allocatable=True)
        self.network.add_reservation(id="pool3", cidr="10.0.0.50-10.0.0.51", comment="Small Pool", allocatable=True)

    def test_find_or_allocate_hostname(self):
        # Should allocate next free IP
        alloc1 = self.network.find_or_allocate_hostname("host1")
        self.assertEqual(alloc1.hostname, "host1")
        self.assertEqual(str(alloc1.ip), "10.0.0.10")

        # Should return existing IP
        alloc2 = self.network.find_or_allocate_hostname("host1")
        self.assertEqual(alloc1, alloc2)

        # Allocate another
        alloc3 = self.network.find_or_allocate_hostname("host2")
        self.assertEqual(str(alloc3.ip), "10.0.0.11")

    def test_find_or_allocate_range_new(self):
        allocs = self.network.find_or_allocate_range("web-nodes", 3)
        self.assertEqual(len(allocs), 1)  # one Allocation object covering a range
        self.assertEqual(allocs[0].cidr, "10.0.0.10-10.0.0.12")
        self.assertEqual(allocs[0].comment, "web-nodes")

    def test_find_or_allocate_range_existing(self):
        # Pre-allocate
        self.network.find_or_allocate_range("db-nodes", 2)

        # Should return the same
        allocs = self.network.find_or_allocate_range("db-nodes", 2)
        self.assertEqual(allocs[0].cidr, "10.0.0.10-10.0.0.11")

        # Expand the range in-place instead of appending a second adjacent fragment
        allocs2 = self.network.find_or_allocate_range("db-nodes", 4)
        self.assertEqual(len(allocs2), 1)
        self.assertEqual(allocs2[0].cidr, "10.0.0.10-10.0.0.13")
        self.assertEqual(len(self.network.allocations), 1)

    def test_find_or_allocate_range_too_many(self):
        self.network.find_or_allocate_range("nodes", 3)
        with self.assertRaises(ValueError):
            self.network.find_or_allocate_range("nodes", 2)

    def test_find_or_allocate_range_split(self):
        # We need 4 IPs, but pools are fragmented or block is missing
        # pool1 is 10-20 (11 IPs)
        # pool2 is 30-40 (11 IPs)
        # pool3 is 50-51 (2 IPs)
        # Let's allocate 10-18, leaving 2 IPs in pool1
        self.network.find_or_allocate_range("fill", 9)
        # Let's allocate all of pool2
        self.network.find_or_allocate_range("fill2", 11)

        # Request 4 IPs. It should take the 2 remaining from pool1, and 2 from pool3
        allocs = self.network.find_or_allocate_range("split", 4)
        self.assertEqual(len(allocs), 2)
        self.assertEqual(allocs[0].cidr, "10.0.0.19-10.0.0.20")
        self.assertEqual(allocs[1].cidr, "10.0.0.50-10.0.0.51")

    def test_find_or_allocate_range_no_space(self):
        with self.assertRaises(ValueError):
            self.network.find_or_allocate_range("huge", 100)

    def test_delete_allocation(self):
        self.network.find_or_allocate_hostname("host1")
        self.network.find_or_allocate_hostname("host2")

        self.assertEqual(len(self.network.allocations), 2)

        count = self.network.delete_allocations(hostname="host1")
        self.assertEqual(count, 1)
        self.assertEqual(len(self.network.allocations), 1)
        self.assertEqual(self.network.allocations[0].hostname, "host2")

        count = self.network.delete_allocations(hostname="notfound")
        self.assertEqual(count, 0)

    def test_find_or_allocate_with_existing_cidr_allocation(self):
        # Create a network 10.0.0.0/22 (like the user's setup)
        from src.net_mgmt.core import Allocation

        net = Network(name="net1", cidr="10.0.0.0/22")
        net.add_reservation(id="hosts", cidr="10.0.3.0/24", comment="hosts", allocatable=True)

        # Pre-allocate 10.0.3.0 as a CIDR/range allocation
        net.allocations.append(Allocation(cidr="10.0.3.0", comment="foo"))

        # Now find_or_allocate_hostname on hosts pool
        alloc = net.find_or_allocate_hostname("other-host", "hosts")

        # It should correctly skip 10.0.3.0 (which is allocated under cidr) and allocate 10.0.3.1!
        self.assertEqual(str(alloc.ip), "10.0.3.1")
        self.assertEqual(alloc.hostname, "other-host")

    def test_find_or_allocate_persists_standard_yaml_formatting_and_indented_lists(self):
        import shutil
        import tempfile

        from src.net_mgmt.loader import load_network_from_file

        test_dir = tempfile.mkdtemp()
        try:
            networks_dir = os.path.join(test_dir, "networks")
            os.makedirs(networks_dir)
            net_file = os.path.join(networks_dir, "app_net.yaml")
            with open(net_file, "w", encoding="utf-8") as f:
                f.write(
                    "# App Network Header\n"
                    "cidr: 10.0.0.0/24\n"
                    "description: Test app network\n"
                    "# Reservation section\n"
                    "reservations:\n"
                    "  - id: pool1\n"
                    "    cidr: 10.0.0.0/28\n"
                    "    allocatable: true\n"
                )

            net = load_network_from_file(net_file)
            net.find_or_allocate_hostname("web01.internal")
            net.find_or_allocate_range("db-cluster", 2)

            with open(net_file, "r", encoding="utf-8") as f:
                content = f.read()

            # Verify list elements have 2-space indentation under reservations and allocations
            self.assertIn("reservations:\n  - id: pool1", content)
            self.assertIn("allocations:\n  - ip: 10.0.0.7\n    hostname: web01.internal", content)
            self.assertIn("  - cidr: 10.0.0.8-10.0.0.9\n    comment: db-cluster", content)

            # Verify comments preserved
            self.assertIn("# App Network Header", content)
            self.assertIn("# Reservation section", content)

            # Verify key ordering: cidr -> description -> reservations -> allocations
            lines = content.splitlines()
            cidr_idx = next(i for i, line in enumerate(lines) if "cidr: 10.0.0.0/24" in line)
            desc_idx = next(i for i, line in enumerate(lines) if "description: Test app network" in line)
            res_idx = next(i for i, line in enumerate(lines) if "reservations:" in line)
            alloc_idx = next(i for i, line in enumerate(lines) if "allocations:" in line)
            self.assertTrue(cidr_idx < desc_idx < res_idx < alloc_idx)
            # Verify format idempotency: running net-mgmt format should skip because it is already formatted!
            from click.testing import CliRunner

            from src.net_mgmt.cli import cli

            runner = CliRunner()
            fmt_result = runner.invoke(cli, ["format", "--path", networks_dir])
            self.assertEqual(fmt_result.exit_code, 0)
            self.assertIn("Formatted: 0 file(s)", fmt_result.output)
            self.assertIn("Skipped: 1 file(s)", fmt_result.output)
        finally:
            shutil.rmtree(test_dir)

    def test_find_or_allocate_preserves_inline_item_comments(self):
        import shutil
        import tempfile

        from src.net_mgmt.loader import load_network_from_file

        test_dir = tempfile.mkdtemp()
        try:
            networks_dir = os.path.join(test_dir, "networks")
            os.makedirs(networks_dir)
            net_file = os.path.join(networks_dir, "app_net.yaml")
            with open(net_file, "w", encoding="utf-8") as f:
                f.write(
                    "cidr: 10.0.0.0/24\n"
                    "reservations:\n"
                    "  - id: pool1 # Pool 1 inline comment\n"
                    "    cidr: 10.0.0.0/28\n"
                    "    allocatable: true\n"
                    "allocations:\n"
                    "  - ip: 10.0.0.7 # First host comment\n"
                    "    hostname: existing-host\n"
                )

            net = load_network_from_file(net_file)
            net.find_or_allocate_hostname("new-host")

            with open(net_file, "r", encoding="utf-8") as f:
                content = f.read()

            self.assertIn("# Pool 1 inline comment", content)
            self.assertIn("# First host comment", content)
            self.assertIn("hostname: new-host", content)
        finally:
            shutil.rmtree(test_dir)

    def test_allocate_with_duplicate_reservation_id_first_non_allocatable(self):
        # Network with 2 reservations sharing the same ID 'pool'
        # First reservation is NOT allocatable, second reservation IS allocatable
        net = Network(name="test_alloc", cidr="10.0.0.0/24")
        net.add_reservation(id="pool", cidr="10.0.0.10-10.0.0.20", comment="Non-allocatable part", allocatable=False)
        net.add_reservation(id="pool", cidr="10.0.0.30-10.0.0.40", comment="Allocatable part", allocatable=True)

        # 1. get_next_free_ip with reservation_id="pool" should allocate from the second reservation (10.0.0.30)
        next_ip = net.get_next_free_ip("pool")
        self.assertEqual(str(next_ip), "10.0.0.30")

        # 2. find_or_allocate_hostname with reservation_id="pool" should succeed and take from the second reservation
        alloc = net.find_or_allocate_hostname("host1.internal", reservation_id="pool")
        self.assertEqual(str(alloc.ip), "10.0.0.30")
        self.assertEqual(alloc.hostname, "host1.internal")

        # 3. Next allocation should take the next free IP in the second reservation (10.0.0.31)
        alloc2 = net.find_or_allocate_hostname("host2.internal", reservation_id="pool")
        self.assertEqual(str(alloc2.ip), "10.0.0.31")

        # 4. find_or_allocate_range with reservation_id="pool" should also take from the second reservation
        range_allocs = net.find_or_allocate_range("cluster", 2, reservation_id="pool")
        self.assertEqual(len(range_allocs), 1)
        self.assertEqual(range_allocs[0].cidr, "10.0.0.32-10.0.0.33")

        # 5. Network validation should pass
        net.validate()

    def test_allocate_from_file_with_same_id_first_non_allocatable(self):
        import shutil
        import tempfile

        from click.testing import CliRunner

        from src.net_mgmt.cli import cli
        from src.net_mgmt.loader import load_network_from_file

        test_dir = tempfile.mkdtemp()
        try:
            networks_dir = os.path.join(test_dir, "networks")
            os.makedirs(networks_dir)
            net_file = os.path.join(networks_dir, "split_net.yaml")
            with open(net_file, "w", encoding="utf-8") as f:
                f.write(
                    "cidr: 10.0.0.0/24\n"
                    "reservations:\n"
                    "  - id: service_pool\n"
                    "    cidr: 10.0.0.10-10.0.0.20\n"
                    "    comment: Reserved static block\n"
                    "    allocatable: false\n"
                    "  - id: service_pool\n"
                    "    cidr: 10.0.0.30-10.0.0.40\n"
                    "    comment: Dynamic allocatable block\n"
                    "    allocatable: true\n"
                )

            # Use CLI to find_or_allocate_hostname with --reservation-id
            runner = CliRunner()
            result = runner.invoke(
                cli,
                [
                    "find-or-allocate-hostname",
                    "split_net",
                    "srv01.example.com",
                    "--reservation-id",
                    "service_pool",
                    "--path",
                    networks_dir,
                ],
            )
            self.assertEqual(result.exit_code, 0)
            self.assertIn("10.0.0.30", result.output)

            # Validate database
            val_res = runner.invoke(cli, ["validate", "--path", networks_dir, "--format"])
            self.assertEqual(val_res.exit_code, 0)

            # Reload and check
            net = load_network_from_file(net_file)
            self.assertEqual(len(net.allocations), 1)
            self.assertEqual(str(net.allocations[0].ip), "10.0.0.30")
            self.assertEqual(len(net.reservations), 2)
            self.assertEqual(net.reservations[0].allocatable, False)
            self.assertEqual(net.reservations[1].allocatable, True)
        finally:
            shutil.rmtree(test_dir)

    def test_find_or_allocate_range_extends_non_highest_existing_range_upward(self):
        """Regression test for c24fd4f: when highest range is blocked, extend another existing range in-place."""
        from src.net_mgmt.core import Allocation

        net = Network(name="egress_net", cidr="10.177.20.0/22")
        net.add_reservation(id="vips", cidr="10.177.20.10-10.177.20.12", comment="VIPs", allocatable=True)
        net.add_reservation(
            id="egress-services",
            cidr="10.177.22.0-10.177.23.254",
            comment="Egress",
            allocatable=True,
        )
        net.allocations.extend(
            [
                Allocation(cidr="10.177.22.0-10.177.22.9", comment="cluster-egress"),
                Allocation(cidr="10.177.23.225-10.177.23.243", hostname="legacy-auto-1", comment="cluster-egress"),
                Allocation(ip="10.177.23.244", hostname="cluster-egress-monitoring"),
            ]
        )

        # Request +1 IP (29 -> 30): should extend 10.177.22.0-9 -> 10.177.22.0-10 in egress-services,
        # NOT spill into vips (10.177.20.10) or append a separate entry!
        allocs = net.find_or_allocate_range("cluster-egress", 30)
        self.assertEqual([a.cidr for a in allocs], ["10.177.22.0-10.177.22.10", "10.177.23.225-10.177.23.243"])

        # Request +9 more IPs (30 -> 39): continues extending in-place to 10.177.22.0-19
        allocs2 = net.find_or_allocate_range("cluster-egress", 39)
        self.assertEqual([a.cidr for a in allocs2], ["10.177.22.0-10.177.22.19", "10.177.23.225-10.177.23.243"])
        net.validate()

    def test_find_or_allocate_range_extends_downward_when_blocked_above(self):
        """When an existing range at top of pool is blocked above, grow downward instead of fragmenting."""
        from src.net_mgmt.core import Allocation

        net = Network(name="top_down", cidr="162.23.123.0/25")
        net.add_reservation(
            id="egress-services",
            cidr="162.23.123.64-162.23.123.126",
            comment="Egress",
            allocatable=True,
        )
        net.allocations.extend(
            [
                Allocation(cidr="162.23.123.64-162.23.123.71", comment="metallb"),
                Allocation(cidr="162.23.123.122-162.23.123.125", hostname="legacy-auto", comment="simple-egress"),
                Allocation(ip="162.23.123.126", hostname="monitoring-egress"),
            ]
        )

        allocs = net.find_or_allocate_range("simple-egress", 8)
        self.assertEqual(len(allocs), 1)
        self.assertEqual(allocs[0].cidr, "162.23.123.118-162.23.123.125")
        self.assertEqual(allocs[0].hostname, "legacy-auto")
        net.validate()

    def test_find_or_allocate_range_option_a_partial_pockets_and_bridge_coalesce(self):
        """Option A fills bridge gaps and adjacent pockets around existing ranges before opening new blocks."""
        from src.net_mgmt.core import Allocation

        net = Network(name="pockets", cidr="10.0.0.0/24")
        net.add_reservation(id="pool1", cidr="10.0.0.10-10.0.0.20", comment="Pool 1", allocatable=True)
        net.add_reservation(id="pool2", cidr="10.0.0.30-10.0.0.40", comment="Pool 2", allocatable=True)

        # Two ranges with a 2-IP bridge gap (.13-.14) between them, 1 free IP below (.10), 1 free IP above (.17),
        # and .18-.20 occupied by another service.
        net.allocations.extend(
            [
                Allocation(cidr="10.0.0.11-10.0.0.12", comment="svc"),
                Allocation(cidr="10.0.0.15-10.0.0.16", comment="svc"),
                Allocation(cidr="10.0.0.18-10.0.0.20", comment="other"),
            ]
        )

        # Request 6 total IPs (+2): fills bridge gap .13-.14 and coalesces both ranges into 10.0.0.11-10.0.0.16!
        allocs = net.find_or_allocate_range("svc", 6)
        self.assertEqual([a.cidr for a in allocs], ["10.0.0.11-10.0.0.16"])

        # Request 10 total IPs (+4): consumes .17 (right pocket, 1 IP) + .10 (left pocket, 1 IP) -> 10.0.0.10-10.0.0.17,
        # and allocates remaining 2 IPs from pool2 -> 10.0.0.30-10.0.0.31!
        allocs2 = net.find_or_allocate_range("svc", 10)
        self.assertEqual([a.cidr for a in allocs2], ["10.0.0.10-10.0.0.17", "10.0.0.30-10.0.0.31"])
        net.validate()

    def test_ipv6_large_pool_low_address_and_extension(self):
        """Ensure IPv6 /64 interval math scales instantly and handles low integer offsets without IPv4 coercion."""
        net = Network(name="v6_low", cidr="::/64", reserve_gateway=False, reserve_internal=False)
        net.add_reservation(id="pool", cidr="::10-::ffff:ffff:ffff", comment="Huge v6 pool", allocatable=True)

        allocs1 = net.find_or_allocate_range("v6-egress", 4)
        self.assertEqual([a.cidr for a in allocs1], ["::10-::13"])

        allocs2 = net.find_or_allocate_range("v6-egress", 8)
        self.assertEqual([a.cidr for a in allocs2], ["::10-::17"])
        net.validate()

    def test_compact_allocations_merges_feasible_and_respects_boundaries(self):
        from src.net_mgmt.core import Allocation

        net = Network(name="compact_net", cidr="10.177.20.0/22")
        net.add_reservation(id="res_a", cidr="10.177.20.16-10.177.20.31", comment="Pool A", allocatable=True)
        net.add_reservation(id="res_b", cidr="10.177.20.32-10.177.20.63", comment="Pool B", allocatable=True)
        net.add_reservation(
            id="egress",
            cidr="10.177.22.0-10.177.23.254",
            comment="Egress",
            allocatable=True,
        )

        net.allocations.extend(
            [
                # 1. Adjacent across TWO SEPARATE reservations (res_a ends .31, res_b starts .32): MUST NOT merge!
                Allocation(cidr="10.177.20.28-10.177.20.31", comment="cross-res"),
                Allocation(cidr="10.177.20.32-10.177.20.35", comment="cross-res"),
                # 2. Adjacent single-IP host allocations sharing a comment: MUST NOT merge!
                Allocation(ip="10.177.20.40", hostname="vip-1", comment="shared-vip-comment"),
                Allocation(ip="10.177.20.41", hostname="vip-2", comment="shared-vip-comment"),
                # 3. Adjacent aligned /prefix subnets in res_b: SHOULD merge and preserve /prefix notation!
                Allocation(cidr="10.177.20.48/29", comment="pod-subnet"),
                Allocation(cidr="10.177.20.56/29", comment="pod-subnet"),
                # 4. Adjacent ranges with None hostnames: SHOULD merge!
                Allocation(cidr="10.177.22.0-10.177.22.9", comment="simple-egress"),
                Allocation(cidr="10.177.22.10-10.177.22.19", comment="simple-egress"),
                # 5. Adjacent ranges with mismatched legacy hostnames across /24: SHOULD merge & clear hostname!
                Allocation(cidr="10.177.22.225-10.177.22.255", hostname="egress-auto-4", comment="simple-egress"),
                Allocation(cidr="10.177.23.0-10.177.23.119", hostname="egress-auto-2", comment="simple-egress"),
                # 6. Non-adjacent range with same comment: stays separate and keeps its hostname
                Allocation(cidr="10.177.23.225-10.177.23.243", hostname="egress-auto-1", comment="simple-egress"),
            ]
        )

        # Dry run reports 3 merge groups without mutating allocations
        dry_merges = net.compact_allocations(dry_run=True)
        self.assertEqual(len(dry_merges), 3)
        self.assertEqual(len(net.allocations), 11)

        # Real compact mutates and validates cleanly
        merges = net.compact_allocations(save=False)
        self.assertEqual(len(merges), 3)
        self.assertEqual(len(net.allocations), 8)
        net.validate()

        by_cidr = {a.cidr: a for a in net.allocations if a.cidr}
        self.assertIn("10.177.20.28-10.177.20.31", by_cidr)
        self.assertIn("10.177.20.32-10.177.20.35", by_cidr)
        self.assertIn("10.177.20.48/28", by_cidr)
        self.assertIn("10.177.22.0-10.177.22.19", by_cidr)
        self.assertIn("10.177.22.225-10.177.23.119", by_cidr)
        self.assertIsNone(by_cidr["10.177.22.225-10.177.23.119"].hostname)
        self.assertEqual(by_cidr["10.177.23.225-10.177.23.243"].hostname, "egress-auto-1")

    def test_cli_compact_and_format_validate_compact_flags(self):
        import shutil
        import tempfile

        from click.testing import CliRunner

        from src.net_mgmt.cli import cli
        from src.net_mgmt.loader import load_network_from_file

        test_dir = tempfile.mkdtemp()
        try:
            networks_dir = os.path.join(test_dir, "networks")
            os.makedirs(networks_dir)
            net_file = os.path.join(networks_dir, "compact_cli.yaml")
            initial_yaml = (
                "cidr: 10.0.0.0/24\n"
                "reservations:\n"
                "  - id: egress\n"
                "    cidr: 10.0.0.10-10.0.0.99\n"
                "    comment: Egress pool\n"
                "    allocatable: true\n"
                "allocations:\n"
                "  - cidr: 10.0.0.10-10.0.0.19 # Keep inline range comment\n"
                "    hostname: legacy-1\n"
                "    comment: app-egress\n"
                "  - cidr: 10.0.0.20-10.0.0.29\n"
                "    hostname: legacy-2\n"
                "    comment: app-egress\n"
                "  - cidr: 10.0.0.30-10.0.0.34\n"
                "    comment: app-egress\n"
            )
            with open(net_file, "w", encoding="utf-8") as f:
                f.write(initial_yaml)

            runner = CliRunner()

            # 1. Plain `format` does NOT compact unless --compact is passed
            fmt_only = runner.invoke(cli, ["format", "--path", networks_dir])
            self.assertEqual(fmt_only.exit_code, 0)
            net_after_fmt = load_network_from_file(net_file)
            self.assertEqual(len(net_after_fmt.allocations), 3)

            # 2. `compact --dry-run` previews without modifying the file
            dry_res = runner.invoke(cli, ["compact", "--dry-run", "--network", "compact_cli", "--path", networks_dir])
            self.assertEqual(dry_res.exit_code, 0)
            self.assertIn("[DRY-RUN] Network 'compact_cli': would compact 2 allocation(s)", dry_res.output)
            self.assertIn(
                "10.0.0.10-10.0.0.19 + 10.0.0.20-10.0.0.29 + 10.0.0.30-10.0.0.34 -> 10.0.0.10-10.0.0.34",
                dry_res.output,
            )
            self.assertEqual(len(load_network_from_file(net_file).allocations), 3)

            # 3. `compact` applies compaction and preserves inline YAML comment
            comp_res = runner.invoke(cli, ["compact", "--path", networks_dir])
            self.assertEqual(comp_res.exit_code, 0)
            self.assertIn("Compacted 2 allocation(s) across 1 network(s).", comp_res.output)
            compacted_net = load_network_from_file(net_file)
            self.assertEqual(len(compacted_net.allocations), 1)
            self.assertEqual(compacted_net.allocations[0].cidr, "10.0.0.10-10.0.0.34")
            self.assertIsNone(compacted_net.allocations[0].hostname)
            with open(net_file, "r", encoding="utf-8") as f:
                saved_text = f.read()
            self.assertIn("# Keep inline range comment", saved_text)

            # 4. Also verify `validate --format --compact` and `format --compact`
            with open(net_file, "w", encoding="utf-8") as f:
                f.write(initial_yaml)
            val_comp = runner.invoke(cli, ["validate", "--format", "--compact", "--path", networks_dir])
            self.assertEqual(val_comp.exit_code, 0)
            self.assertIn("Compacted 2 allocation(s) across 1 network(s).", val_comp.output)
            self.assertEqual(len(load_network_from_file(net_file).allocations), 1)

            with open(net_file, "w", encoding="utf-8") as f:
                f.write(initial_yaml)
            fmt_comp = runner.invoke(cli, ["format", "--compact", "--path", networks_dir])
            self.assertEqual(fmt_comp.exit_code, 0)
            self.assertIn("Compacted 2 allocation(s) across 1 network(s).", fmt_comp.output)
            self.assertEqual(len(load_network_from_file(net_file).allocations), 1)
        finally:
            shutil.rmtree(test_dir)

    def test_compact_preserves_between_item_section_comments_and_format_idempotency(self):
        import shutil
        import tempfile

        from click.testing import CliRunner

        from src.net_mgmt.cli import cli

        test_dir = tempfile.mkdtemp()
        try:
            networks_dir = os.path.join(test_dir, "networks")
            os.makedirs(networks_dir)
            net_file = os.path.join(networks_dir, "section_comments.yaml")
            with open(net_file, "w", encoding="utf-8") as f:
                f.write(
                    "cidr: 10.0.0.0/24\n"
                    "reservations:\n"
                    "  - id: egress\n"
                    "    cidr: 10.0.0.10-10.0.0.99\n"
                    "    comment: Egress pool\n"
                    "    allocatable: true\n"
                    "allocations:\n"
                    "  - cidr: 10.0.0.10-10.0.0.19 # first block\n"
                    "    comment: app-egress\n"
                    "  - cidr: 10.0.0.20-10.0.0.29 # second block\n"
                    "    comment: app-egress\n"
                    "  # --- MetalLB VIP pools ---\n"
                    "  - cidr: 10.0.0.50-10.0.0.59\n"
                    "    comment: metallb-pool\n"
                )

            runner = CliRunner()
            res = runner.invoke(cli, ["compact", "--path", networks_dir])
            self.assertEqual(res.exit_code, 0)

            with open(net_file, "r", encoding="utf-8") as f:
                saved = f.read()
            self.assertIn("# --- MetalLB VIP pools ---", saved)
            self.assertIn("# first block ; second block", saved)

            fmt_res = runner.invoke(cli, ["format", "--path", networks_dir])
            self.assertEqual(fmt_res.exit_code, 0)
            self.assertIn("Formatted: 0 file(s)", fmt_res.output)
        finally:
            shutil.rmtree(test_dir)

    def test_combined_left_and_right_single_range_extension_and_system_res_boundary(self):
        """Test Step 2 combined (left + right) single-range fit and embedded sys-internal boundary."""
        from src.net_mgmt.core import Allocation, Reservation

        # Subnet-wide allocatable reservation: .0 (sys-network), .1 (sys-gateway), .2-.6 (sys-internal)
        net = Network(
            name="combined_net",
            cidr="10.0.0.0/24",
            reservations=[Reservation(id="all", cidr="10.0.0.0/24", comment="All", allocatable=True)],
        )
        # .7-.8 (2 IPs) free on left (stopped at .6 by sys-internal!), .9-.10 existing, .11-.12 (2 IPs) free on right,
        # .13-.15 occupied by other, .16-.254 free.
        net.allocations.extend(
            [
                Allocation(cidr="10.0.0.9-10.0.0.10", comment="svc"),
                Allocation(cidr="10.0.0.13-10.0.0.15", comment="other"),
            ]
        )

        # Request 5 total IPs (+3): neither right (2) nor left (2) suffices alone, combined (4 >= 3) fits in 1 range!
        allocs = net.find_or_allocate_range("svc", 5)
        self.assertEqual([a.cidr for a in allocs], ["10.0.0.8-10.0.0.12"])

        # Request 6 total IPs (+1): grows downward to .7 and stops cleanly before sys-internal (.2-.6)
        allocs2 = net.find_or_allocate_range("svc", 6)
        self.assertEqual([a.cidr for a in allocs2], ["10.0.0.7-10.0.0.12"])
        net.validate()

    def test_negative_count_and_rollback_on_validation_or_save_failure(self):
        from src.net_mgmt.core import Allocation, Reservation

        with self.assertRaisesRegex(ValueError, "non-negative"):
            self.network.find_or_allocate_range("bad", -1)

        # Aggregate network cannot hold allocations -> validate() fails after allocation attempt; must roll back!
        agg_net = Network(
            name="agg_rollback",
            cidr="10.0.0.0/24",
            aggregate=True,
            reservations=[Reservation(id="p", cidr="10.0.0.10-10.0.0.20", comment="p", allocatable=True)],
        )
        with self.assertRaises(ValueError):
            agg_net.find_or_allocate_range("fail-svc", 2)
        self.assertEqual(agg_net.allocations, [])

        # Compact rollback when validate() fails on aggregate network
        agg_net.allocations = [
            Allocation(cidr="10.0.0.10-10.0.0.11", comment="c"),
            Allocation(cidr="10.0.0.12-10.0.0.13", comment="c"),
        ]
        with self.assertRaises(ValueError):
            agg_net.compact_allocations(save=False)
        self.assertEqual([a.cidr for a in agg_net.allocations], ["10.0.0.10-10.0.0.11", "10.0.0.12-10.0.0.13"])


if __name__ == "__main__":
    unittest.main()
