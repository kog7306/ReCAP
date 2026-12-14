"""Response-first, coverage-aware patrol for one CAGE4 Blue owner.

The transport proposes a control, forwards it, then acknowledges it. Only an
acknowledged action can contribute to coverage or consume response evidence.
"""

from copy import deepcopy
from dataclasses import dataclass
from random import Random

from .bridge import ResponseBridge
from .defense.common import OWNERS, canonical, require, sha
from .response import ResponseLedger

# Changing this domain separator changes the published per-opportunity draws.
_TIE_BREAK_DOMAIN = "S94-V47-U-COUPLING-R1"
PATROL_COOLDOWN = 4


def select_patrol(candidates, last_completed, *, base_seed, owner, phase, tick):
    """Sample uniformly among the least recently inspected eligible hosts.

    Never-inspected hosts precede all finite completion times. Canonical target
    order makes a seeded choice independent of the adapter's menu iteration order.
    """
    require(candidates, "A patrol requires an eligible Analyse action")
    by_host = {}
    for row in candidates:
        descriptor = row["descriptor"]
        require(
            descriptor["family"] == "Analyse" and descriptor["mode"] == "START",
            "Only Analyse starts can be patrol candidates",
        )
        host = descriptor["target"]["host_id"]
        require(host not in by_host, "Duplicate patrol target")
        by_host[host] = row

    oldest = min(last_completed.get(host, -1) for host in by_host)
    tied = [row for host, row in by_host.items() if last_completed.get(host, -1) == oldest]
    tied.sort(key=lambda row: canonical(row["descriptor"]["target"]))
    digest = sha([base_seed, owner, phase, tick, _TIE_BREAK_DOMAIN])
    return Random(int(digest, 16)).choice(tied)


@dataclass
class _Execution:
    execution_id: str
    descriptor: dict
    start_tick: int
    acknowledged_ticks: int = 1

    @property
    def expected_completion(self):
        return self.start_tick + self.descriptor["duration"]


class PatrolPolicy:
    """State for one owner in one episode, constructed before environment reset."""

    def __init__(self, owner, seed, episode_id, horizon=500, *, base_seed=None):
        require(owner in OWNERS, "Unknown Blue agent")
        self.owner = owner
        self.episode_id = episode_id
        self.horizon = horizon
        self.base_seed = seed if base_seed is None else base_seed
        self.bridge = ResponseBridge(owner, episode_id, seed, horizon)
        self.response = ResponseLedger()
        self._owned = None
        self.last_completed = {}
        self.last_patrol_start = {}
        self.tick = -1
        self.last_committed_tick = -1
        self.pending = None
        self.active = None
        self.terminal = None
        self.acks = {}

    def _observe(self, packet, history):
        # The bridge checks repeated observations and the actual control clock.
        self.bridge.observe(packet, history)
        if packet["tick"] == self.tick:
            return
        require(
            self.pending is None and packet["tick"] == self.tick + 1,
            "Expected an acknowledged action and consecutive observation",
        )
        hosts = frozenset(packet["ownstate"]["permissions"]["owned_target_hosts"])
        if self._owned is None:
            self._owned = hosts
        require(hosts == self._owned, "Assigned hosts changed during an episode")
        self.tick = packet["tick"]
        self._complete(packet, history)

    def _complete(self, packet, history):
        action = self.active
        if action is None or self.tick < action.expected_completion:
            return

        state = packet["ownstate"]
        scheduled = state["scheduled_completion"]
        descriptor = action.descriptor
        require(
            self.tick == action.expected_completion
            and isinstance(scheduled, dict)
            and scheduled == state["previous_actual_control"]
            and scheduled["remaining_after"] == 0
            and not packet["busy"]
            and all(scheduled[k] == descriptor[k] for k in ("family", "target", "duration"))
            and action.acknowledged_ticks == descriptor["duration"],
            "Scheduled completion disagrees with the acknowledged action",
        )
        self.active = None
        family = descriptor["family"]
        if family not in ("Analyse", "Restore"):
            return

        host = descriptor["target"]["host_id"]
        raw = history["state"]["last_raw"]
        observed = raw.get("action")
        if not isinstance(observed, dict) or observed.get("action_class") != family:
            return
        attributes = observed.get("attributes", {})
        if isinstance(attributes, dict) and attributes.get("hostname") not in (None, host):
            return
        display = f"{family} {host}"
        if family == "Analyse":
            if observed.get("display", display) != display:
                return
            # Both response-led and patrol analyses update coverage. Completion
            # and the presence of a successful, usable file report are distinct.
            self.last_completed[host] = self.tick

        if observed.get("display") == display and isinstance(attributes, dict):
            self.response.observe_completion(family, host, self.tick, packet, history)

    def _weak_evidence_pending(self, packet):
        for host in packet["ownstate"]["permissions"]["owned_target_hosts"]:
            flags = self.bridge.memory.fresh_host_evidence(host)
            if (
                (flags["pid"] or flags["scanned"])
                and flags["needs_analyse"]
                and not flags["response_ready"]
            ):
                return True
        return False

    def _patrol_candidates(self, packet):
        # A two-tick inspection must fit before the terminal observation.
        if self.tick + 2 > self.horizon - 1 or self._weak_evidence_pending(packet):
            return []
        eligible = []
        for row in self.bridge.rows:
            if not self.bridge.extra_analyse_safe(row):
                continue
            host = row["descriptor"]["target"]["host_id"]
            previous = self.last_patrol_start.get(host)
            if previous is None or self.tick - previous >= PATROL_COOLDOWN:
                eligible.append(row)
        return eligible

    def propose(self, packet, history):
        """Choose an action and message from the owner's current public menu."""
        self._observe(packet, history)
        require(not packet["ownstate"]["terminal"], "Terminal observations have no action")
        if self.pending is not None:
            return deepcopy(self.pending)
        require(self.last_committed_tick == self.tick - 1, "An action was already acknowledged")

        choice = self.response.choose(self.bridge)
        row = choice["row"]
        reason = choice["decision_reason"]
        byte = choice["message_byte"]
        descriptor = row["descriptor"]
        patrol = False
        if descriptor["mode"] == "START" and descriptor["family"] == "Sleep":
            candidates = self._patrol_candidates(packet)
            if candidates:
                row = select_patrol(
                    candidates,
                    self.last_completed,
                    base_seed=self.base_seed,
                    owner=self.owner,
                    phase=packet["ownstate"]["next_transition_phase"],
                    tick=self.tick,
                )
                descriptor = row["descriptor"]
                byte = self.bridge.message_for(row)
                reason = {"rule_id": "OLDEST_COMPLETED_PATROL"}
                patrol = True

        require(
            row in self.bridge.rows and byte in row["message_codes"],
            "Choice outside the current action or message space",
        )
        if descriptor["mode"] == "CONTINUE":
            require(self.active is not None, "Continuation without a start")
            execution_id = self.active.execution_id
        else:
            execution_id = sha([self.episode_id, self.owner, self.tick, descriptor])

        self.pending = {
            "owner": self.owner,
            "episode_id": self.episode_id,
            "tick": self.tick,
            "candidate_key": row["key"],
            "descriptor": deepcopy(descriptor),
            "message_byte": byte,
            "execution_id": execution_id,
            "selected_extra": patrol,
            "decision_reason": deepcopy(reason),
            "raw_receipt_ref": deepcopy(packet["raw_receipt_ref"]),
        }
        return deepcopy(self.pending)

    def commit(self, tick, key, byte):
        """Record an actual dispatch once, including on a repeated acknowledgment."""
        if tick in self.acks:
            cached = self.acks[tick]
            require(
                cached["candidate_key"] == key and cached["message_byte"] == byte,
                "Conflicting duplicate acknowledgment",
            )
            return deepcopy(cached)

        proposal = self.pending
        require(proposal is not None and tick == self.tick, "Missing proposal")
        require(
            proposal["candidate_key"] == key and proposal["message_byte"] == byte,
            "Acknowledgment differs from proposal",
        )
        actual = {**proposal, "transport_acknowledged": True}
        descriptor = actual["descriptor"]
        starting = descriptor["mode"] == "START"
        if starting:
            require(self.active is None, "New action over an ongoing execution")
        else:
            require(
                descriptor["mode"] == "CONTINUE"
                and self.active is not None
                and self.active.execution_id == actual["execution_id"]
                and all(
                    self.active.descriptor[k] == descriptor[k]
                    for k in ("family", "target", "duration")
                ),
                "Continuation differs from active execution",
            )

        self.bridge.acknowledge(actual)
        if starting:
            self.active = _Execution(actual["execution_id"], descriptor, tick)
            if actual["selected_extra"]:
                self.last_patrol_start[descriptor["target"]["host_id"]] = tick
            if descriptor["family"] == "Restore":
                self.response.consume(descriptor["target"]["host_id"], tick)
        else:
            self.active.acknowledged_ticks += 1

        self.acks[tick] = actual
        self.last_committed_tick = tick
        self.pending = None
        return deepcopy(actual)

    def observe_terminal(self, packet, history):
        """Accept the final observation, including any action completing there."""
        require(
            self.terminal is None
            and packet["ownstate"]["terminal"]
            and packet["tick"] == self.horizon - 1,
            "Expected one terminal observation",
        )
        self._observe(packet, history)
        self.terminal = {"tick": self.tick, "raw_ref": deepcopy(packet["raw_receipt_ref"])}
