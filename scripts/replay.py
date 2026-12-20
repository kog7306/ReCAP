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
    configure(team, seed["seed_id"], arm, rep)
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
            meter.observe(team, rewards["blue_agent_0"])
    team.finish(observations)
    return meter.result()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed_id", help="Registered ID, for example TEST001 or R87054")
    parser.add_argument("--arm", default="O1", choices=ARMS)
    parser.add_argument("--rep", type=int, default=0, choices=range(4))
    args = parser.parse_args()
    if os.getenv("PYTHONHASHSEED") != "0":
        parser.error("Start a fresh Python process with PYTHONHASHSEED=0")
    try:
        seed = lookup("seeds.csv", seed_id=args.seed_id)
        ref = lookup("episodes.csv", seed_id=args.seed_id, arm=args.arm, rep=args.rep)
    except ValueError as error:
        parser.error(str(error))
    result = simulate(seed, args.arm, args.rep)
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
