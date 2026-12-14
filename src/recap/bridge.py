"""Validate each owner observation and commit only acknowledged controls."""

from copy import deepcopy

from .defense.common import require, sha
from .defense.lawful import validate_packet
from .defense.memory import DefenderMemory
from .defense.policy import DefenderPolicy


class ResponseBridge:
    """Keep the response policy's memory aligned with actual execution."""

    def __init__(self, owner, episode_id, seed, horizon):
        self.selector = DefenderPolicy(owner)
        self.owner, self.episode_id, self.seed, self.horizon = owner, episode_id, seed, horizon
        self.memory = DefenderMemory(owner)
        self.tick = -1
        self.last_ack_tick = -1
        self.last_actual = None
        self.input_sha256 = None
        self.packet = None
        self.rows = None

    def observe(self, packet, history):
        digest = sha(packet)
        tick = packet.get("tick")
        if tick == self.tick:
            require(digest == self.input_sha256, "CHANGED_SAME_TICK_INPUT")
            require(
                sha(history["state"]["last_raw"]) == packet["raw_receipt_ref"]["sha256"],
                "CHANGED_SAME_TICK_RECEIPT",
            )
            return
        require(type(tick) is int and tick == self.tick + 1, "BRIDGE_OBSERVATION_CLOCK")
        require(self.last_ack_tick == tick - 1, "PREVIOUS_ACTUAL_ACK_REQUIRED")
        rows = validate_packet(packet, self.owner, self.selector.limits)
        st = packet["ownstate"]
        require(st["horizon"] == self.horizon, "BRIDGE_HORIZON")
        previous = st.get("previous_actual_control")
        if self.last_actual is None:
            require(tick == 0 and previous is None, "BRIDGE_INITIAL_CONTROL")
        else:
            require(previous == self.last_actual, "PREVIOUS_CONTROL_MISMATCH")
            remaining = previous["remaining_after"]
            require(packet["busy"] == (remaining > 0), "ACTUAL_BUSY_CONTINUITY")
            if remaining:
                pending = st.get("pending") or {}
                require(
                    all(pending.get(k) == previous[k] for k in ("family", "target"))
                    and pending.get("remaining_before") == remaining,
                    "ACTUAL_PENDING_CONTINUITY",
                )
        self.memory.observe(packet, history)
        self.tick, self.packet, self.rows, self.input_sha256 = tick, packet, rows, digest

    def reference_choice(self):
        require(
            self.packet is not None and not self.packet["ownstate"]["terminal"],
            "NO_NONTERMINAL_PACKET",
        )
        row, reason = self.selector._choose(self.packet, self.rows, self.memory)
        return {
            "row": deepcopy(row),
            "decision_reason": deepcopy(reason),
            "message_byte": self.selector._message(row, self.packet),
        }

    def message_for(self, row):
        require(row in self.rows, "REFERENCE_MESSAGE_ROW_NOT_CURRENT")
        return self.selector._message(row, self.packet)

    def extra_analyse_safe(self, row):
        require(self.packet is not None, "NO_PACKET")
        d = row["descriptor"]
        if (
            row not in self.rows
            or self.packet["busy"]
            or self.packet["ownstate"]["terminal"]
            or d["mode"] != "START"
            or d["family"] != "Analyse"
            or d["duration"] != 2
        ):
            return False
        clock = self.memory.clock
        if clock["to_allow"]:
            return False  # Never spend an extra diagnostic slot over a release obligation.
        reserved, slots = len(clock["to_allow_next"]), clock.get("ticks_to_boundary")
        return not (reserved and slots is not None and d["duration"] > slots - reserved)

    def acknowledge(self, actual):
        require(
            self.packet is not None and not self.packet["ownstate"]["terminal"],
            "BRIDGE_ACK_WITHOUT_PACKET",
        )
        require(
            actual["owner"] == self.owner
            and actual["tick"] == self.tick
            and actual.get("transport_acknowledged") is True,
            "BRIDGE_ACK_IDENTITY",
        )
        require(self.last_ack_tick == self.tick - 1, "BRIDGE_DUPLICATE_ACK")
        matches = [r for r in self.rows if r["key"] == actual["candidate_key"]]
        require(
            len(matches) == 1
            and matches[0]["descriptor"] == actual["descriptor"]
            and actual["message_byte"] in matches[0]["message_codes"],
            "BRIDGE_ACK_NOT_CURRENT_CANDIDATE",
        )
        self.memory.note_commit(actual)
        self.last_ack_tick = self.tick
        self.last_actual = deepcopy(actual["descriptor"])
