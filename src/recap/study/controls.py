"""Study interventions on the response ledger with patrol and scheduling held fixed."""

from collections import Counter
from hashlib import sha256

from ..defense.common import canonical
from ..response import ResponseLedger, _EvidenceView
from ..runner import TRANSITIONS

PROBABILITY_QUARTERS = {"A25": 1, "A50": 2, "A75": 3}
ARMS = ("O1", "O0", *PROBABILITY_QUARTERS, "PLUS", "POST", "HISTORY", "RAND", "ALL")


def draw(*items):
    """Stable 64-bit draw. The two namespace literals are part of the randomization."""
    return int.from_bytes(sha256(canonical(items).encode()).digest()[:8], "big")


def admit(seed_id, replicate, owner, host, epoch, arm):
    key = ("S94-V87/episode-v1", seed_id, replicate, owner, host, epoch)
    return draw(*key) < PROBABILITY_QUARTERS[arm] * (1 << 62)


class Intervention(ResponseLedger):
    """Apply a comparison policy locally. Reports are still recorded and consumed."""

    def __init__(self, seed_id, replicate, owner, arm):
        super().__init__()
        self.sid, self.rep, self.owner, self.arm = seed_id, replicate, owner, arm
        self.epoch = Counter()
        self.admitted = {}

    def observe_completion(self, family, host, tick, packet, history):
        previous = self.restored_at.get(host)
        super().observe_completion(family, host, tick, packet, history)
        if family == "Restore" and self.restored_at.get(host) != previous:
            self.epoch[host] += 1
            if self.arm in PROBABILITY_QUARTERS:
                self.admitted[host] = admit(
                    self.sid, self.rep, self.owner, host, self.epoch[host], self.arm
                )

    def choose(self, bridge):
        # Filter the view used by choose only. Consumption always sees the full ledger.
        if self.arm in PROBABILITY_QUARTERS:
            keep = self.reports
            try:
                self.reports = {h: r for h, r in keep.items() if self.admitted[h]}
                return super().choose(bridge)
            finally:
                self.reports = keep
        if self.arm in ("PLUS", "POST"):
            choice = super().choose(bridge)
        else:
            choice = bridge.reference_choice()
        desc = choice["row"]["descriptor"]
        if (
            self.arm == "O0"
            or bridge.packet["busy"]
            or desc["family"] != "Remove"
            or desc["mode"] != "START"
            or bridge.tick + 5 > TRANSITIONS
        ):
            return choice
        host = desc["target"]["host_id"]
        if self.arm in ("POST", "HISTORY") and host not in self.restored_at:
            return choice
        if self.arm == "RAND":
            value = draw("V88-random", self.sid, self.owner, host, bridge.tick)
            if value * 1516 >= 876 * (1 << 64):
                return choice
        # Pass the same host through the native ranker so the duration, release
        # reservation, action mask and higher-priority responses still apply.
        view = _EvidenceView(bridge.memory, {host: bridge.tick})
        row, reason = bridge.selector._choose(bridge.packet, bridge.rows, view)
        other = row["descriptor"]
        if (
            other["family"] != "Restore"
            or other["mode"] != "START"
            or other["target"]["host_id"] != host
        ):
            return choice
        reason = dict(reason, rule_id="STUDY_" + self.arm, source_action="Remove")
        reason.pop("evidence", None)
        return dict(row=row, decision_reason=reason, message_byte=bridge.message_for(row))


def configure(team, seed_id, arm, replicate):
    """Install comparison ledgers on a fresh team. O1 uses the unmodified release."""
    if arm not in ARMS or replicate not in ((1, 2, 3) if arm in PROBABILITY_QUARTERS else (0,)):
        raise ValueError("Use repeats 1–3 for intermediate arms and 0 otherwise")
    if arm != "O1":
        for owner, agent in team.agents.items():
            agent.core.response = Intervention(seed_id, replicate, owner, arm)
