"""Policy semantics using only owner-local, synthetic observations."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from recap.defense.common import sha
from recap.controller import PatrolPolicy, select_patrol
from recap.response import ResponseLedger

HOST = "office_network_subnet_user_host_0"


def analyse(host):
    return {
        "key": "inspect " + host,
        "descriptor": {
            "family": "Analyse",
            "mode": "START",
            "duration": 2,
            "target": {"host_id": host},
        },
        "message_codes": [0],
    }


class PatrolTests(unittest.TestCase):
    def test_never_inspected_then_oldest_completion(self):
        rows = [analyse(host) for host in ("a", "b", "c")]
        params = dict(base_seed=10, owner="blue_agent_0", phase=1, tick=220)
        completed = {"a": 100, "b": 34}
        self.assertEqual(select_patrol(rows, completed, **params), rows[2])
        completed["c"] = 219
        self.assertEqual(select_patrol(rows, completed, **params), rows[1])
        self.assertEqual(select_patrol(rows, {}, **params), select_patrol(rows[::-1], {}, **params))

    def test_idle_fallback_and_repeated_ack(self):
        sleep = {
            "key": "sleep",
            "message_codes": [0],
            "descriptor": {"family": "Sleep", "mode": "START", "duration": 1, "target": {}},
        }
        bridge = Mock(rows=[sleep, analyse(HOST)], packet={"busy": False})
        bridge.reference_choice.return_value = {
            "row": sleep,
            "message_byte": 0,
            "decision_reason": {},
        }
        bridge.extra_analyse_safe.return_value = False
        bridge.memory.fresh_host_evidence.return_value = {"pid": False, "scanned": False}
        packet = {
            "tick": 0,
            "busy": False,
            "raw_receipt_ref": {},
            "ownstate": {"terminal": False, "permissions": {"owned_target_hosts": [HOST]}},
        }
        with patch("recap.controller.ResponseBridge", return_value=bridge):
            policy = PatrolPolicy("blue_agent_0", 3, "example")
        decision = policy.propose(packet, {})
        self.assertEqual(decision["descriptor"], sleep["descriptor"])
        self.assertEqual(decision, policy.propose(packet, {}))
        first = policy.commit(0, "sleep", 0)
        self.assertEqual(first, policy.commit(0, "sleep", 0))
        bridge.acknowledge.assert_called_once()
        self.assertEqual(policy.last_completed, {})
        self.assertEqual(policy.last_patrol_start, {})

    def test_patrol_respects_cooldown_pending_evidence_and_horizon(self):
        row = analyse(HOST)
        bridge = Mock(rows=[row])
        bridge.extra_analyse_safe.return_value = True
        flags = {"pid": True, "scanned": False, "needs_analyse": False, "response_ready": False}
        bridge.memory.fresh_host_evidence.return_value = flags
        with patch("recap.controller.ResponseBridge", return_value=bridge):
            policy = PatrolPolicy("blue_agent_0", 3, "example", horizon=11)
        packet = {"ownstate": {"permissions": {"owned_target_hosts": [HOST]}}}
        policy.last_patrol_start[HOST] = 4
        policy.tick = 7
        self.assertEqual(policy._patrol_candidates(packet), [])
        policy.tick = 8
        self.assertEqual(policy._patrol_candidates(packet), [row])
        flags["needs_analyse"] = True
        self.assertEqual(policy._patrol_candidates(packet), [])
        flags["needs_analyse"] = False
        policy.tick = 9
        self.assertEqual(policy._patrol_candidates(packet), [])

    def test_coverage_changes_on_completion_even_without_a_file_match(self):
        row = analyse(HOST)
        bridge = Mock(rows=[row], packet={"busy": False})
        bridge.reference_choice.return_value = {
            "row": row,
            "message_byte": 0,
            "decision_reason": {},
        }
        with patch("recap.controller.ResponseBridge", return_value=bridge):
            policy = PatrolPolicy("blue_agent_0", 7, "example", horizon=3)
        packet = {
            "tick": 0,
            "busy": False,
            "raw_receipt_ref": {},
            "ownstate": {"terminal": False, "permissions": {"owned_target_hosts": [HOST]}},
        }
        policy.propose(packet, {})
        policy.commit(0, row["key"], 0)
        self.assertEqual(policy.last_completed, {})

        continuation = {**row, "descriptor": {**row["descriptor"], "mode": "CONTINUE"}}
        bridge.rows = [continuation]
        bridge.packet = {"busy": True}
        bridge.reference_choice.return_value = {
            "row": continuation,
            "message_byte": 0,
            "decision_reason": {},
        }
        policy.propose({**packet, "tick": 1, "busy": True}, {})
        policy.commit(1, row["key"], 0)
        self.assertEqual(policy.last_completed, {})

        finished = {**continuation["descriptor"], "remaining_after": 0}
        state = {
            "terminal": True,
            "previous_actual_control": finished,
            "scheduled_completion": finished,
            "permissions": {"owned_target_hosts": [HOST]},
        }
        raw = {"action": {"action_class": "Analyse", "display": "Analyse " + HOST}, "success": True}
        policy.observe_terminal(
            {**packet, "tick": 2, "ownstate": state}, {"state": {"last_raw": raw}}
        )
        self.assertEqual(policy.last_completed, {HOST: 2})
        self.assertEqual(policy.last_patrol_start, {})


class RestorationTests(unittest.TestCase):
    def setUp(self):
        self.ledger = ResponseLedger()
        self.packet = {"ownstate": {"permissions": {"owned_target_hosts": [HOST]}}}
        self.record = {"File Name": "sample", "Path": "/example", "Density": 0.95}
        self.fingerprint = sha({"host": HOST, "container": "Files", "record": self.record})
        self.history = {
            "state": {
                "last_raw": {"success": True, HOST: {"Files": [self.record]}},
                "signatures": {
                    self.fingerprint: {"first_seen": 1, "host": HOST, "container": "Files"}
                },
            }
        }

    def complete(self, family, tick):
        self.ledger.observe_completion(family, HOST, tick, self.packet, self.history)

    def test_epoch_freshness_and_consumption(self):
        self.complete("Analyse", 2)
        self.assertFalse(list(self.ledger._eligible(HOST, 2)))
        self.complete("Restore", 7)
        self.complete("Analyse", 9)
        self.assertTrue(list(self.ledger._eligible(HOST, 17)))
        self.assertFalse(list(self.ledger._eligible(HOST, 18)))
        self.complete("Analyse", 20)
        self.assertTrue(list(self.ledger._eligible(HOST, 20)))
        self.ledger.consume(HOST, 20)
        self.history["state"]["last_raw"]["success"] = False
        self.complete("Restore", 25)
        self.history["state"]["last_raw"]["success"] = True
        self.complete("Analyse", 27)
        self.assertFalse(list(self.ledger._eligible(HOST, 27)))
        self.complete("Restore", 32)
        self.complete("Analyse", 34)
        self.assertTrue(list(self.ledger._eligible(HOST, 34)))

    def test_missing_provenance_or_conflicting_identity(self):
        self.complete("Restore", 7)
        signatures = self.history["state"]["signatures"]
        self.history["state"]["signatures"] = {}
        self.complete("Analyse", 9)
        self.assertFalse(list(self.ledger._eligible(HOST, 9)))
        self.history["state"]["signatures"] = signatures
        self.history["state"]["last_raw"][HOST]["System info"] = {"Hostname": "other"}
        self.complete("Analyse", 11)
        self.assertFalse(list(self.ledger._eligible(HOST, 11)))

    def test_release_takes_priority_over_a_fresh_report(self):
        self.complete("Restore", 7)
        self.complete("Analyse", 9)
        release = {"decision_reason": {"rule_id": "R1P_RELEASE_NEXT_PHASE"}}
        bridge = SimpleNamespace(tick=9, packet={"busy": False}, reference_choice=lambda: release)
        self.assertEqual(self.ledger.choose(bridge), release)


if __name__ == "__main__":
    unittest.main()
