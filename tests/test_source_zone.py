"""Exercise incoming traffic evidence using synthetic Enterprise action labels."""

import unittest

from recap import build_team
from recap.defense.common import OWNED_ZONES, ZONES, canonical, phase_at_observation
from recap.defense.memory import DefenderMemory
from recap.defense.policy import DefenderPolicy
from recap.defense.source_zones import SourceZones
from recap.transport.candidates import descriptor
from recap.transport.evidence_ledger import EvidenceLedger

OWNER = "blue_agent_0"
DST = OWNED_ZONES[OWNER][0]
HOST = DST + "_server_host_3"
SRC = "contractor_network_subnet"
TARGET = {"from_zone": SRC, "to_owned_zone": DST}
KEY = canonical(TARGET)
NETWORKS = {zone: f"10.{i}.0.0/24" for i, zone in enumerate(ZONES)}
ADDRESS = NETWORKS[SRC].replace(".0/24", ".19")


def labels(owner=OWNER):
    return ["Sleep"] + [
        f"BlockTrafficZone {dst} ({NETWORKS[dst]}) <- {src} ({NETWORKS[src]})"
        for dst in OWNED_ZONES[owner]
        for src in ZONES
        if src != dst
    ]


def observation(**connection):
    return {HOST: {"Connections": [{"remote_address": ADDRESS, **connection}]}}


class LabelTests(unittest.TestCase):
    def test_only_incoming_routes_to_owned_destinations(self):
        owner = "blue_agent_4"
        zones = SourceZones(owner, labels(owner))
        for dst in OWNED_ZONES[owner]:
            self.assertEqual(
                zones.direction(ADDRESS, dst), canonical({"from_zone": SRC, "to_owned_zone": dst})
            )
        self.assertIsNone(zones.direction(ADDRESS, DST))
        self.assertIsNone(zones.direction("invalid", OWNED_ZONES[owner][0]))

    def test_incomplete_ambiguous_and_foreign_maps_are_rejected(self):
        original = labels()
        alias = original[1].replace(NETWORKS[DST], "192.0.2.0/24")
        overlap = [label.replace(NETWORKS[SRC], NETWORKS[DST]) for label in original]
        for bad in [original[:-1], original + [alias], overlap, labels("blue_agent_1")]:
            with self.subTest(labels=bad), self.assertRaises(ValueError):
                SourceZones(OWNER, bad)

    def test_default_and_legacy_mode(self):
        self.assertTrue(build_team(None, policy_seed=1).source_zone)
        self.assertFalse(build_team(None, policy_seed=1, source_zone=False).source_zone)
        with self.assertRaises(ValueError):
            build_team(None, policy_seed=1, source_zone="false")


class DirectionTests(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger(OWNER)
        self.memory = DefenderMemory(OWNER)
        self.memory.bind_action_labels(labels())

    def observe(self, raw, blocked=False, terminal=False):
        tick = self.ledger.tick + 1
        self.ledger.observe(raw, tick)
        packet = {
            "agent": OWNER,
            "tick": tick,
            "busy": False,
            "raw_receipt_ref": {"tick": tick, "sha256": self.ledger.raw_receipts[-1]["sha256"]},
            "ownstate": {
                "permissions": {"owned_target_hosts": [HOST]},
                "terminal": terminal,
                "peer_reports": [],
                "horizon": 12,
                "phase": phase_at_observation(tick, 12),
                "own_block_reports": {
                    KEY: {"source": "test", "blocked": blocked, "receipt_tick": tick}
                },
            },
        }
        self.memory.observe(packet, self.ledger.history_view())
        return packet

    def test_unresolved_scan_can_trigger_block_then_allow_without_restore(self):
        self.observe({})
        packet = self.observe(observation())
        self.assertEqual(self.memory.directions[KEY]["attacker_from_zone_tick"], 1)
        self.assertEqual(set(self.memory.hosts), {HOST})
        self.assertFalse(self.memory.fresh_host_evidence(HOST)["tier_a"])

        # In this short episode, the route is allowed in phase 0, disallowed
        # in phase 1, then required again in phase 2.
        policy = DefenderPolicy(OWNER)
        rows = [
            {"key": "block", "descriptor": descriptor("BlockTrafficZone", TARGET)},
            {"key": "restore", "descriptor": descriptor("Restore", {"host_id": HOST})},
            {"key": "sleep", "descriptor": descriptor("Sleep")},
        ]
        self.assertEqual(policy._choose(packet, rows, self.memory)[0]["key"], "sleep")
        for _ in range(4):
            packet = self.observe(observation())
        self.assertEqual(self.memory.directions[KEY]["attacker_from_zone_tick"], 1)
        self.assertEqual(policy._choose(packet, rows, self.memory)[0]["key"], "block")
        self.observe({}, blocked=True)
        packet = self.observe({}, blocked=True)
        self.assertEqual(self.memory.clock["to_allow_next"], [TARGET])
        rows.append({"key": "allow", "descriptor": descriptor("AllowTrafficZone", TARGET)})
        self.assertEqual(policy._choose(packet, rows, self.memory)[0]["key"], "allow")

    def test_repeated_scan_cannot_refresh_its_first_receipt(self):
        self.observe({})
        self.observe(observation())
        for _ in range(9):
            self.observe(observation())
        self.assertEqual(self.memory.directions[KEY]["attacker_from_zone_tick"], 1)
        self.assertFalse(self.memory.fresh_host_evidence(HOST)["scanned"])

    def test_reject_boot_self_echo_unmapped_and_terminal_evidence(self):
        self.observe(observation())
        self.observe(observation())
        self.observe(observation(local_address=ADDRESS))
        self.observe(observation(remote_port=8800))
        self.observe(observation(remote_address="192.0.2.1"))
        self.observe(observation(remote_port=1234), terminal=True)
        self.assertIsNone(self.memory.directions[KEY]["attacker_from_zone_tick"])

    def test_process_connection_is_bound_to_the_observed_destination(self):
        self.observe({})
        raw = {HOST: {"Processes": [{"Connections": [{"remote_address": ADDRESS}]}]}}
        self.observe(raw)
        self.assertEqual(self.memory.directions[KEY]["attacker_from_zone_tick"], 1)

    def test_legacy_mode_still_uses_direct_host_evidence(self):
        self.memory = DefenderMemory(OWNER)
        self.observe({})
        self.observe(observation())
        self.assertIsNone(self.memory.directions[KEY]["attacker_from_zone_tick"])
        remote = SRC + "_user_host_1"
        self.observe(observation(remote_address=remote))
        self.assertEqual(self.memory.directions[KEY]["attacker_from_zone_tick"], 2)
        self.assertTrue(self.memory.fresh_host_evidence(remote)["tier_a"])


if __name__ == "__main__":
    unittest.main()
