"""Run one five-owner ReCAP episode with the stock CAGE4 Enterprise scenario."""

import argparse
import json
import os
import random
import sys
from collections import Counter
from contextlib import redirect_stdout

from . import __version__, build_team
from .transport.message_codec import AGENTS

TRANSITIONS = 499


def _seed(value):
    seed = int(value)
    if not 0 <= seed <= 2**32 - 1:
        raise argparse.ArgumentTypeError("expected a seed between 0 and 4294967295")
    return seed


def create_team(env_seed, policy_seed, global_seed, *, source_zone=True):
    """Construct the fixed scenario and a fresh team. Call team.reset(env_seed) next.

    The upstream simulator uses Python and NumPy process-wide random streams.
    Use a new process per episode for a reproducible benchmark.
    """
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import numpy as np
    from CybORG import CybORG
    from CybORG.Agents import EnterpriseGreenAgent, FiniteStateRedAgent, SleepAgent
    from CybORG.Simulator.Scenarios import EnterpriseScenarioGenerator

    random.seed(global_seed)
    np.random.seed(global_seed)
    scenario = EnterpriseScenarioGenerator(
        blue_agent_class=SleepAgent,
        green_agent_class=EnterpriseGreenAgent,
        red_agent_class=FiniteStateRedAgent,
        steps=TRANSITIONS + 1,
    )
    env = CybORG(scenario, seed=env_seed)
    return build_team(env, policy_seed=policy_seed, base_seed=env_seed, source_zone=source_zone)


def run_episode(*, env_seed, policy_seed, global_seed, steps=TRANSITIONS):
    """Run a full episode or a prefix of the same 500-step scenario."""
    if type(steps) is not int or not 1 <= steps <= TRANSITIONS:
        raise ValueError(f"steps must be in 1..{TRANSITIONS}")
    seeds = dict(env_seed=env_seed, policy_seed=policy_seed, global_seed=global_seed)
    team = create_team(**seeds)
    observations = team.reset(env_seed)
    starts = Counter()
    occupied = Counter()
    total_reward = 0.0
    for tick in range(steps):
        actions = team.decide(observations)
        observations, rewards, terminated, truncated, _ = team.step(actions)
        terminal = tick == TRANSITIONS - 1
        if any(bool(terminated[a]) != terminal or truncated[a] for a in AGENTS):
            raise RuntimeError(f"Unexpected termination at transition {tick + 1}")
        # The environment replicates a single Blue reward across all five owners.
        reward = rewards[AGENTS[0]]
        if any(rewards[a] != reward for a in AGENTS):
            raise RuntimeError("Inconsistent Blue team rewards")
        total_reward += reward
        for agent in team.agents.values():
            decision = agent.cached_decision
            if not decision["transport_acknowledged"]:
                raise RuntimeError("Unacknowledged control")
            descriptor = decision["descriptor"]
            occupied[descriptor["family"]] += 1
            if descriptor["mode"] == "START":
                starts[descriptor["family"]] += 1
    complete = steps == TRANSITIONS
    if complete:
        team.finish(observations)
    return {
        "policy": "ReCAP",
        "version": __version__,
        "seeds": seeds,
        "transitions": steps,
        "complete": complete,
        "team_return": total_reward,
        "official_example_return": total_reward - reward if complete else None,
        "action_starts": dict(starts),
        "occupied_agent_ticks": dict(occupied),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"ReCAP {__version__}")
    parser.add_argument(
        "--seed", type=_seed, default=42, help="environment and patrol seed (default 42)"
    )
    parser.add_argument("--policy-seed", type=_seed, help="owner seed base (defaults to --seed)")
    parser.add_argument("--global-seed", type=_seed, help="Python/NumPy seed (defaults to --seed)")
    parser.add_argument(
        "--steps", type=int, default=TRANSITIONS, help="transitions, 1..499 (default 499)"
    )
    args = parser.parse_args()
    if not 1 <= args.steps <= TRANSITIONS:
        parser.error("--steps must be in 1..499")
    try:
        # Keep stdout machine-readable, even when a simulator dependency prints.
        with redirect_stdout(sys.stderr):
            result = run_episode(
                env_seed=args.seed,
                policy_seed=args.seed if args.policy_seed is None else args.policy_seed,
                global_seed=args.seed if args.global_seed is None else args.global_seed,
                steps=args.steps,
            )
    except ModuleNotFoundError as exc:
        if exc.name == "CybORG":
            parser.exit(
                1, "CAGE4 is missing. Run python scripts/setup_cage4.py in your active venv.\n"
            )
        raise
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
