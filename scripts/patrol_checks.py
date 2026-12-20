"""Replay one secondary study condition in a fresh process.

    PYTHONHASHSEED=0 python scripts/patrol_checks.py TEST001 --case Reset
    PYTHONHASHSEED=0 python scripts/patrol_checks.py VAL001 --case K16
    PYTHONHASHSEED=0 python scripts/patrol_checks.py TEST001 --case D8

D6 and D8 use the assigned workload on the 32 registered primary seeds.
For the full cohort summaries from archived counts use reproduction/reproduce.py.
"""

import argparse
import csv
import json
import math
import os
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from recap import controller
from recap.controller import select_patrol
from recap.response import ResponseLedger
from recap.runner import TRANSITIONS, create_team
from recap.study.metrics import Observer

DATA = Path(__file__).resolve().parents[1] / "reproduction" / "data"
RULES = ("ReCAP", "Reset", "Uniform")


def record(name, **fields):
    with (DATA / f"{name}.csv").open(encoding="utf-8-sig") as stream:
        matches = [r for r in csv.DictReader(stream) if all(r[k] == v for k, v in fields.items())]
    if len(matches) != 1:
        raise ValueError(f"Expected one registered {name} row for {fields}")
    return matches[0]


class QueuedResponse(ResponseLedger):
    """Vary report lifetime only. Direct evidence keeps its usual freshness."""

    def __init__(self, delta, *, start=None, focal=None):
        super().__init__()
        self.delta = delta
        self.start = start
        self.focal = focal
        self.excluded = {focal}

    def _eligible(self, host, tick):
        # All tested lifetimes are at most the standard eight ticks.
        for key, report in super()._eligible(host, tick):
            if tick - report.tick <= self.delta:
                yield key, report

    def choose(self, bridge):
        choice = super().choose(bridge)
        if self.start is None:
            return choice
        lag = bridge.tick - self.start
        if lag not in (0, 5, 8):
            return choice
        if bridge.packet["busy"] or bridge.memory.clock["to_allow"]:
            raise ValueError("Assigned decision slot unavailable")
        if lag == 0:
            d = choice["row"]["descriptor"]
            if (
                d["family"] != "Restore"
                or d["target"]["host_id"] != self.focal
                or d == bridge.reference_choice()["row"]["descriptor"]
            ):
                raise ValueError("Registered evidence-based restoration did not recur")
        if lag in (0, 8):
            fresh = any(r.tick == self.start for _, r in self._eligible(self.focal, bridge.tick))
            if fresh != (lag <= self.delta):
                raise ValueError("Unexpected eligibility of the original report")
        if lag == 8:
            return choice
        family = "Restore" if lag == 0 else "Remove"
        clock = bridge.memory.clock
        slots = clock["ticks_to_boundary"]
        reserved = len(clock["to_allow_next"])
        pool = []
        for row in bridge.rows:
            d = row["descriptor"]
            if d["mode"] != "START" or d["family"] != family:
                continue
            if reserved and d["duration"] > slots - reserved:
                continue
            host = d["target"]["host_id"]
            if host not in self.excluded:
                pool.append((host, row["key"], row))
        if not pool:
            raise ValueError("No eligible host for the controlled workload")
        host, _, row = min(pool)
        self.excluded.add(host)
        return dict(
            row=row,
            decision_reason={"rule_id": "ASSIGNED_WORKLOAD"},
            message_byte=bridge.message_for(row),
        )


def coverage(team):
    """Use acknowledged starts. A later Restore closes the previous follow-up."""
    starts = {}
    eligible = reinspected = 0
    for agent in team.agents.values():
        users = agent.core.bridge.packet["ownstate"]["permissions"]["owned_target_hosts"]
        starts.update(
            {h: [] for h in users if h.startswith("operational_zone_b_subnet_user_host_")}
        )
        deadline = {}
        for tick, action in agent.core.acks.items():
            d = action["descriptor"]
            if d["mode"] != "START" or d["family"] not in ("Analyse", "Restore"):
                continue
            host = d["target"]["host_id"]
            end = tick + d["duration"]
            if d["family"] == "Restore":
                deadline.pop(host, None)
                if end + 10 <= TRANSITIONS:
                    deadline[host] = end + 10
                    eligible += 1
            else:
                reinspected += int(end <= deadline.pop(host, -1))
                if host in starts and 167 <= tick < 334:
                    starts[host].append(tick)
    gaps = [max(b - a - 1 for a, b in zip([166, *xs], [*xs, 334])) for xs in starts.values()]
    return dict(
        otb_gap=mean(gaps),
        otb_inspections=mean(map(len, starts.values())),
        eligible=eligible,
        reinspected=reinspected,
    )


def replay(seed_id, case):
    if os.environ.get("PYTHONHASHSEED") != "0":
        raise ValueError("Set PYTHONHASHSEED=0 before starting Python")
    if case in RULES:
        expected = record("patrol", seed_id=seed_id, rule=case)
    elif case == "D0":
        expected = record("immediate", seed_id=seed_id)
    elif case in ("K4", "K16"):
        expected = record("revisit", seed_id=seed_id, kappa=case[1:])
    else:
        expected = record("lifetime", seed_id=seed_id, delta=case[1:])
    source = "sensitivity_seeds" if expected.get("cohort") == "sensitivity" else "seeds"
    seeds = record(source, seed_id=seed_id)
    args = {k: int(seeds[k]) for k in ("env_seed", "policy_seed", "global_seed")}
    team = create_team(**args)
    if case.startswith("D"):
        # Assign only the registered workload. No expected outcome is supplied to the policy.
        for owner, agent in team.agents.items():
            workload = {}
            if owner == expected.get("owner"):
                workload = dict(start=int(expected["tick"]), focal=expected["host"])
            agent.core.response = QueuedResponse(int(case[1:]), **workload)

    def rank(candidates, completed, **kwargs):
        if case == "Uniform":
            completed = {}
        elif case == "Reset":
            memory = team.agents[kwargs["owner"]].core.bridge.memory
            completed = completed.copy()
            for host, row in memory.hosts.items():
                if row["last_restore_tick"] is not None:
                    completed[host] = max(completed.get(host, -1), row["last_restore_tick"])
        return select_patrol(candidates, completed, **kwargs)

    obs = team.reset(args["env_seed"])
    meter = Observer(team.wrapper.env.environment_controller)
    kappa = int(expected.get("kappa", 4))
    with (
        patch.object(controller, "PATROL_COOLDOWN", kappa),
        patch.object(controller, "select_patrol", rank),
        meter.capture(),
    ):
        for tick in range(TRANSITIONS):
            obs, rewards, done, cut, _ = team.step(team.decide(obs))
            if any(cut.values()) or any(v != (tick == TRANSITIONS - 1) for v in done.values()):
                raise ValueError("Unexpected episode boundary")
            meter.observe(team, rewards["blue_agent_0"])
        team.finish(obs)
    results = meter.result()
    if case in RULES:
        actual = coverage(team)
    elif case == "D0":
        actual = {k: results[k] for k in ("rmst2", "availability", "lwf")}
    elif case.startswith("K"):
        actual = {k: results[k] for k in ("rmst2", "patrol")}
    else:
        acks = team.agents[expected["owner"]].core.acks
        d = acks[int(expected["tick"]) + 8]["descriptor"]
        same = d["family"] == "Restore" and d["target"]["host_id"] == expected["host"]
        actual = {"focal_restore": int(same)}
    if results["action"] != expected["action"]:
        raise ValueError("Episode control signature differs from archive")
    checked = ["action"]
    for field, value in actual.items():
        if not expected[field]:
            continue
        if value is None or not math.isclose(
            value, float(expected[field]), rel_tol=0, abs_tol=1e-10
        ):
            raise ValueError(f"{field} differs from archive: {value} vs {expected[field]}")
        checked.append(field)
    return dict(
        seed_id=seed_id, case=case, kappa=kappa, measured=actual, checked=checked, matched=True
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("seed_id")
    parser.add_argument("--case", choices=(*RULES, "K4", "K16", "D0", "D6", "D8"), required=True)
    options = parser.parse_args()
    print(json.dumps(replay(options.seed_id, options.case), indent=2))
