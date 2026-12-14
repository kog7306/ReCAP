"""Construct a legal decision packet from one owner's native observation and action space."""

import copy

from ..defense.common import PACKET_SCHEMA, phase_at_observation
from .candidates import (
    canonical,
    enumerate_candidates,
    host_zone,
    native_action,
    permissions,
)
from .evidence_ledger import EvidenceLedger, digest, normalize, success_value
from .message_codec import AGENTS, OWNED_ZONES, ZONES, encode, to_byte

FAMILY_STATUS = {
    "Monitor": 2,
    "Analyse": 2,
    "Remove": 3,
    "BlockTrafficZone": 3,
    "Restore": 4,
    "AllowTrafficZone": 4,
    "DeployDecoy": 7,
}


class LawfulAdapter:
    """Maintain commitments, permissions and message support for one Blue agent.

    Each observation begins one decision tick. A repeated call with the same
    inputs returns the existing packet. A multi-tick action has exactly one
    continuation in its menu until its scheduled completion.
    """

    def __init__(self, agent, horizon=500):
        if agent not in AGENTS or type(horizon) is not int or horizon < 3:
            raise ValueError("canonical own agent and public horizon")
        self.agent, self.horizon = agent, horizon
        self.ledger = EvidenceLedger(agent)
        self.tick = -1
        self.pending = None
        self.last_commit = None
        self.cached_packet = None
        self.cached_input_sha = None
        self.own_block_reports = {}

    def reset(self, public_initial, action_space):
        self.__init__(self.agent, self.horizon)
        return self.packet(public_initial, action_space, tick=0)

    def packet(self, observation, action_space, tick=None):
        if tick is None:
            tick = (
                self.tick
                if self.cached_packet is not None and self.last_commit is None
                else self.tick + 1
            )
        if type(tick) is not int or not 0 <= tick <= self.horizon - 1:
            raise ValueError("public decision clock")
        raw = normalize(observation)
        perm = permissions(self.agent, action_space)
        input_sha = digest({"raw": raw, "permissions": perm, "tick": tick})
        if tick == self.tick:
            if input_sha != self.cached_input_sha:
                raise ValueError("changed observation/action space at the same decision tick")
            return copy.deepcopy(self.cached_packet)
        if tick != self.tick + 1 or (self.tick >= 0 and self.last_commit is None):
            raise ValueError("consecutive observation follows exactly one commit")
        completion = None
        previous_actual_control = (
            copy.deepcopy(self.last_commit["descriptor"]) if self.last_commit else None
        )
        if self.last_commit is not None and self.last_commit["descriptor"]["remaining_after"] == 0:
            completion = self.last_commit["descriptor"]
        self.ledger.observe(raw, tick, completion)
        # The first native observation in a busy tick carries IN_PROGRESS. Do
        # not infer completion/cleanup from later default Monitor observations.
        success = raw.get("success")
        progress = isinstance(success, dict) and success.get("name") == "IN_PROGRESS"
        if self.tick >= 0 and progress != (self.pending is not None):
            # Unknown/non-enum fixtures are permitted for pure contract tests;
            # a native TernaryEnum receipt must agree with our own commitment.
            if isinstance(success, dict) and success.get("enum") == "TernaryEnum":
                raise ValueError("own native IN_PROGRESS disagrees with commitment ledger")
        if tick == 0:
            # Public fixed Enterprise scenario contract: State.__init__ starts
            # blocks={}; only this owner may change the destination-side rules.
            self.own_block_reports = {
                canonical({"from_zone": src, "to_owned_zone": dst}): {
                    "blocked": False,
                    "receipt_tick": 0,
                    "source": "PUBLIC_FIXED_SCENARIO_INITIAL_EMPTY_BLOCKS",
                }
                for dst in perm["allowed_owned_subnets"]
                for src in ZONES
                if src != dst
            }
        if completion and completion["family"] in ("BlockTrafficZone", "AllowTrafficZone"):
            t = completion["target"]
            action_receipt = raw.get("action")
            matched = (
                isinstance(action_receipt, dict)
                and action_receipt.get("action_class") == completion["family"]
            )
            value = (
                completion["family"] == "BlockTrafficZone"
                if matched and success_value(success) is True
                else None
            )
            self.own_block_reports[canonical(t)] = {
                "blocked": value,
                "receipt_tick": tick,
                "source": "OWN_MATCHED_COMPLETION"
                if value is not None
                else "UNKNOWN_COMPLETION_HOLD",
            }
        self.tick, self.cached_input_sha = tick, input_sha
        self.last_commit = None
        candidates, perm = enumerate_candidates(
            self.agent,
            action_space,
            self.pending,
            tick=tick,
            horizon=self.horizon,
            block_reports=self.own_block_reports,
        )
        phase = phase_at_observation(tick, self.horizon)
        known_hosts = [
            {
                "host_id": h,
                "zone": host_zone(h),
                "role": "server" if "_server_host_" in h else "user",
            }
            for h in perm["owned_target_hosts"]
        ]
        snapshot = {
            "agent": self.agent,
            "tick": tick,
            "horizon": self.horizon,
            "phase": phase,
            "next_transition_phase": phase_at_observation(tick + 1, self.horizon),
            "terminal": tick >= self.horizon - 1,
            "busy": self.pending is not None,
            "pending": copy.deepcopy(self.pending),
            "owned_zones": perm["allowed_owned_subnets"],
            "permissions": perm,
            "known_hosts": known_hosts,
            "own_block_reports": copy.deepcopy(self.own_block_reports),
            "firewall_unknown_pairs": [
                k for k, v in self.own_block_reports.items() if v["blocked"] is None
            ],
            "peer_reports": copy.deepcopy(list(self.ledger.peer_last.values())),
            "current_peer_receipt": copy.deepcopy(self.ledger.peer_receipts[-1]),
            "previous_actual_control": previous_actual_control,
            "scheduled_completion": copy.deepcopy(completion),
            "actual_effect": None,
        }
        for row in candidates:
            row["message_codes"] = self._message_codes(row["descriptor"], snapshot)
        self.cached_packet = {
            "schema": PACKET_SCHEMA,
            "agent": self.agent,
            "tick": tick,
            "busy": snapshot["busy"],
            "candidates": candidates,
            "ownstate": snapshot,
            "raw_receipt_ref": {"tick": tick, "sha256": self.ledger.raw_receipts[-1]["sha256"]},
        }
        return copy.deepcopy(self.cached_packet)

    def _message_codes(self, action, state):
        valid = {0}
        target = action["target"] or {}
        target_zone = target.get("to_owned_zone") or host_zone(target.get("host_id", ""))
        zones = [target_zone] if target_zone else state["owned_zones"]
        status = FAMILY_STATUS.get(action["family"])
        if status:
            for zone in zones:
                valid.add(encode(self.agent, OWNED_ZONES[self.agent].index(zone), status))
        for zone in self.ledger.fresh_zones():
            if zone in state["owned_zones"]:
                slot = OWNED_ZONES[self.agent].index(zone)
                valid.update((encode(self.agent, slot, 1), encode(self.agent, slot, 6)))
        if self.ledger.completions and self.ledger.completions[-1]["tick"] == self.tick:
            prior = self.ledger.completions[-1]["descriptor"]
            if prior["family"] in (
                "Remove",
                "Restore",
                "DeployDecoy",
                "BlockTrafficZone",
                "AllowTrafficZone",
            ):
                prior_target = prior["target"] or {}
                zone = prior_target.get("to_owned_zone") or host_zone(
                    prior_target.get("host_id", "")
                )
                if zone in state["owned_zones"]:
                    valid.add(encode(self.agent, OWNED_ZONES[self.agent].index(zone), 5))
        return sorted(valid)

    def commit(self, candidate_key, raw8):
        byte = to_byte(raw8)
        if self.last_commit is not None:
            if self.last_commit["key"] != candidate_key or self.last_commit["byte"] != byte:
                raise ValueError("different recommit at the same tick")
            return native_action(self.agent, self.last_commit["descriptor"])
        if self.cached_packet is None:
            raise ValueError("prepare packet before commit")
        matches = [r for r in self.cached_packet["candidates"] if r["key"] == candidate_key]
        if len(matches) != 1 or byte not in matches[0]["message_codes"]:
            raise ValueError("commit must match exact legal candidate and message support")
        d = copy.deepcopy(matches[0]["descriptor"])
        # Construct first; invalid vendor imports/constructors do not mutate memory.
        action = native_action(self.agent, d)
        start_tick = self.tick if d["mode"] == "START" else self.pending["start_tick"]
        self.ledger.commit(d, byte)
        self.last_commit = {"tick": self.tick, "key": candidate_key, "byte": byte, "descriptor": d}
        self.pending = (
            None
            if d["remaining_after"] == 0
            else {
                **d,
                "mode": "CONTINUE",
                "remaining_before": d["remaining_after"],
                "remaining_after": d["remaining_after"] - 1,
                "start_tick": start_tick,
            }
        )
        return action
