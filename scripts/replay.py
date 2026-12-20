"""Re-run one registered episode in a fresh process and verify its controls and outcomes."""

import argparse
import csv
import json
import math
import os
from pathlib import Path

from recap.runner import TRANSITIONS, create_team
from recap.study.controls import ARMS, configure
from recap.study.metrics import Observer

DATA = Path(__file__).resolve().parents[1] / "reproduction" / "data"


def lookup(filename, **keys):
    with (DATA / filename).open(encoding="utf-8-sig", newline="") as stream:
        rows = [
            row for row in csv.DictReader(stream) if all(row[k] == str(v) for k, v in keys.items())
        ]
    if len(rows) != 1:
        raise ValueError(f"Expected one registered row in {filename} for {keys}, got {len(rows)}")
    return rows[0]


def simulate(seed, arm, rep):
    args = {k: int(seed[k]) for k in ("env_seed", "policy_seed", "global_seed")}
    team = create_team(**args)
    # Direct only retains the O0 response and traffic rules, suppressing idle inspections.
    # Only the comparison team constructed here is affected.
    if arm == "DIRECT":
        configure(team, seed["seed_id"], "O0", rep)
        for agent in team.agents.values():
            agent.core._patrol_candidates = lambda packet: []
    else:
        configure(team, seed["seed_id"], arm, rep)
    path = []
    observations = team.reset(args["env_seed"])
    meter = Observer(team.wrapper.env.environment_controller)
    with meter.capture():
        for tick in range(TRANSITIONS):
            actions = team.decide(observations)
            observations, rewards, done, truncated, _ = team.step(actions)
            if any(truncated.values()) or any(
                x != (tick == TRANSITIONS - 1) for x in done.values()
            ):
                raise RuntimeError(f"Unexpected termination at tick {tick}")
            if len(set(rewards.values())) != 1:
                raise RuntimeError("Inconsistent replicated Blue rewards")
            down, unknown = meter.totals["down"], meter.totals["unknown"]
            meter.observe(team, rewards["blue_agent_0"])
            if meter.totals["unknown"] > unknown:
                path.append("?")
            elif meter.totals["down"] > down:
                path.append("0")
            else:
                path.append("1")
    team.finish(observations)
    result = meter.result()
    if arm == "DIRECT":
        if result["patrol"]:
            raise RuntimeError("Unexpected patrol under Direct only")
        result["uptime"] = path.count("1")
        # The paper reports confirmed uptime, with all 499 transitions in the denominator.
        result["availability"] = 100 * result["uptime"] / TRANSITIONS
    return result, "".join(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed_id", help="Registered ID, for example TEST001 or R87054")
    parser.add_argument("--arm", default="O1", choices=(*ARMS, "DIRECT"))
    parser.add_argument("--rep", type=int, default=0, choices=range(4))
    args = parser.parse_args()
    if os.getenv("PYTHONHASHSEED") != "0":
        parser.error("Start a fresh Python process with PYTHONHASHSEED=0")
    try:
        seed = lookup("seeds.csv", seed_id=args.seed_id)
        if args.arm == "DIRECT":
            if args.rep != 0 or seed["cohort"] != "primary":
                parser.error("DIRECT requires a primary seed and replicate 0")
        elif args.rep not in ((1, 2, 3) if args.arm in ("A25", "A50", "A75") else (0,)):
            parser.error("Use replicates 1-3 for intermediate policies and 0 otherwise")
        elif seed["cohort"] == "primary" and args.arm in ("HISTORY", "RAND", "ALL"):
            parser.error("Allocation controls require an independent seed")
        elif seed["cohort"] == "independent" and args.arm in ("A25", "A75", "POST"):
            parser.error("This control requires a primary seed")
    except ValueError as error:
        parser.error(str(error))
    result, path = simulate(seed, args.arm, args.rep)
    # Expected outcomes and traces are only read after the episode.
    if args.arm == "DIRECT":
        ref = lookup("direct_only.csv", seed_id=args.seed_id)
    else:
        ref = lookup("episodes.csv", seed_id=args.seed_id, arm=args.arm, rep=args.rep)
    mismatches = {}
    checked = []
    for key in sorted(result.keys() & ref.keys()):
        if not ref[key]:
            continue
        checked.append(key)
        actual = result[key]
        same = (
            actual == ref[key]
            if key == "action"
            else actual is not None
            and math.isclose(float(ref[key]), actual, rel_tol=0, abs_tol=1e-8)
        )
        if not same:
            mismatches[key] = ref[key]
    if seed["cohort"] == "primary" and args.arm in ("DIRECT", "O1"):
        expected = lookup("availability_paths.csv", seed_id=args.seed_id, arm=args.arm)["path"]
        checked.append("availability_path")
        if path != expected:
            mismatches["availability_path"] = expected
        result["unassessed_ticks"] = [t for t, state in enumerate(path, 1) if state == "?"]
    if not {"action", "cost", "rmst2", "availability", "lwf", "reward"}.issubset(checked):
        raise ValueError("Incomplete comparison record")
    print(
        json.dumps(
            dict(
                **vars(args),
                metrics=result,
                checked=checked,
                expected_for_mismatches=mismatches,
                matched=not mismatches,
            ),
            indent=2,
        )
    )
    return int(bool(mismatches))


if __name__ == "__main__":
    raise SystemExit(main())
