"""Read-only episode measurements. No evaluator output is passed to a defender."""

from collections import Counter, deque
from contextlib import contextmanager
from hashlib import sha256

from ..defense.common import canonical
from ..runner import TRANSITIONS

A = "operational_zone_a_subnet"
B = "operational_zone_b_subnet"
CRITICAL = ((A, B), (A,), (B,))


def success(value):
    if type(value) is bool:
        return value
    return {"TRUE": True, "FALSE": False}.get(getattr(value, "name", None))


def restricted(events, rank, horizon=TRANSITIONS):
    """Handle unknown outcomes conservatively and keep censoring separate from time."""
    definite = [t for t, ok in events if ok is True]
    possible = [t for t, ok in events if ok is not False]
    if len(possible) < rank:
        return horizon, 0
    if len(definite) >= rank and definite[rank - 1] == possible[rank - 1]:
        return definite[rank - 1], 1
    return None, None


class Availability:
    def __init__(self):
        self.window = deque(maxlen=10)
        self.phase = None
        self.rate = None

    def step(self, phase, outage, attempts, successes):
        if phase != self.phase or successes is None:
            self.phase = phase
            self.window.clear()
            self.rate = None
        if successes is not None:
            self.window.append((attempts, successes))
            denominator = sum(n for n, _ in self.window)
            if denominator >= 5:
                self.rate = sum(s for _, s in self.window) / denominator
        if outage is True:
            return False
        if outage is None or self.rate is None:
            return None
        return self.rate >= 0.95


def privileged(state):
    return {
        s.hostname
        for agent, records in state.sessions.items()
        if agent.startswith("red")
        for s in records.values()
        if s.active and s.has_privileged_access()
    }


class Observer:
    """Account for boundaries and actual action returns on one stock controller."""

    def __init__(self, controller):
        self.controller = controller
        self.totals = Counter()
        self.access = Availability()
        self.events = []
        self.current = privileged(controller.state)
        self.ended = set()
        self.signature = sha256()
        self.last_reward = 0

    @contextmanager
    def capture(self):
        # Observe the simulator's actual Impact result before observations merge.
        # Each call is forwarded once, without changing the returned observation.
        ctrl = self.controller
        original = ctrl.execute_action

        def observed(action):
            result = original(action)
            if type(action).__name__ == "Impact":
                self.events.append((ctrl.step_count + 1, success(result.data.get("success"))))
            return result

        ctrl.execute_action = observed
        try:
            yield
        finally:
            ctrl.execute_action = original

    def score(self, phase, reward):
        ctrl = self.controller
        state = ctrl.state
        machine = ctrl.team_reward_calculators["Blue"]["BlueRewardMachine"]
        weights = machine.get_phase_rewards(phase)
        penalties = Counter()
        attempts = hits = 0
        complete = True
        for owner, actions in ctrl.action.items():
            if not actions:
                continue
            family = type(actions[0]).__name__
            if family not in ("GreenAccessService", "GreenLocalWork", "Impact"):
                continue
            rows = ctrl.observation[owner].observations
            raw = rows[0].data.get("success") if rows else None
            ok = success(raw)
            if family == "GreenAccessService":
                attempts += 1
                complete &= len(actions) == 1 and ok is not None
                hits += int(ok is True)
            if not any(s.active for s in state.sessions[owner].values()):
                continue
            if family == "Impact":
                # The pinned reward machine uses enum truthiness, whereas the
                # survival endpoint uses explicit TRUE returns only.
                if not raw:
                    continue
                host = actions[0].hostname
                axis = "RIA"
            else:
                if ok is not False:
                    continue
                host = state.ip_addresses[actions[0].ip_address]
                axis = "LWF" if family == "GreenLocalWork" else "ASF"
            penalty = -weights[state.hostname_subnet_map[host].value][axis]
            penalties[axis.lower()] += penalty
            if axis == "LWF":
                self.totals["local_failures"] += 1
                self.totals[f"failures_weight_{penalty}"] += 1
        official = ctrl.reward["Blue"]
        if (
            sum(penalties.values()) != -official["BlueRewardMachine"]
            or sum(official.values()) != reward
        ):
            raise ValueError(f"Reward decomposition mismatch at transition {ctrl.step_count}")
        self.totals.update(penalties)
        self.totals["cost"] -= official["action_cost"]
        self.totals["total"] -= reward
        self.last_reward = reward
        return attempts, hits if complete else None

    def observe(self, team, reward):
        ctrl = self.controller
        state = ctrl.state
        phase = int(state.mission_phase)
        critical = CRITICAL[phase]
        tick = ctrl.step_count - 1
        total = self.totals
        # Privilege is measured at the left boundary, availability at the right.
        hosts = {h for h in self.current if state.hostname_subnet_map[h].value in critical}
        total["priv"] += len(hosts)
        total["priv_return"] += len(hosts & self.ended)
        after = privileged(state)
        self.ended.update(self.current - after)
        self.current = after
        ot = [
            svc.active
            for name, host in state.hosts.items()
            if state.hostname_subnet_map[name].value in critical
            for label, svc in host.services.items()
            if "OT" in str(label).upper()
        ]
        outage = not all(ot) if ot else None
        n, s = self.score(phase, reward)
        available = self.access.step(phase, outage, n, s)
        total["unknown"] += int(available is None)
        total["down"] += int(available is False)
        total["ot_down"] += int(outage is True)
        for owner, agent in team.agents.items():
            decision = agent.cached_decision
            if not decision["transport_acknowledged"]:
                raise ValueError("Unacknowledged control")
            desc = decision["descriptor"]
            entry = [tick, owner, desc, decision["message_byte"]]
            self.signature.update(canonical(entry).encode())
            family = desc["family"]
            if desc["mode"] == "START":
                total[family] += 1
                total["patrol"] += int(decision["selected_extra"])
            if family in ("Analyse", "Restore"):
                total["analyse_ticks" if family == "Analyse" else "occupancy"] += 1

    def result(self):
        d = self.totals
        end = self.controller.step_count
        if end != TRANSITIONS:
            raise ValueError("Incomplete episode")
        first, one = restricted(self.events, 1)
        second, two = restricted(self.events, 2)
        fields = (
            "down",
            "ot_down",
            "unknown",
            "priv",
            "priv_return",
            "lwf",
            "asf",
            "ria",
            "total",
            "cost",
            "occupancy",
            "analyse_ticks",
            "patrol",
            "local_failures",
            "failures_weight_10",
        )
        return dict(
            **{k: d[k] for k in fields},
            first=first,
            first_event=one,
            rmst2=second,
            second_event=two,
            availability=None if d["unknown"] else 100 * (end - d["down"]) / end,
            access_only=d["down"] - d["ot_down"],
            action=self.signature.hexdigest(),
            reward=-d["total"] - self.last_reward,
            remove=d["Remove"],
            restore=d["Restore"],
            block=d["BlockTrafficZone"],
            allow=d["AllowTrafficZone"],
        )
