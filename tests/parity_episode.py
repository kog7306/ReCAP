"""Replay the 1.0.0 regression fixture with source-zone inference disabled.

Run from an installed checkout with PYTHONHASHSEED=0:
    python -m unittest discover -s tests -p parity_episode.py

This opt-in test runs an entire simulator episode. The expected hashes come
from a technical validation seed, outside the paper's performance sample.
"""

import hashlib
import json
import os
import unittest

from recap.runner import create_team

ENV_SEED = 1011898873
POLICY_SEED = 1711983438
GLOBAL_SEED = 1984927156
OWNERS = tuple(f"blue_agent_{index}" for index in range(5))
TRANSITIONS = 499

# SHA-256 of successive canonical JSON records, with no delimiter between rows.
# The occupancy hash is independently computed from the simulator's Blue actions.
REFERENCE = {
    "controls": "02b55d3d359f108e4be3eb5f95bbd5f77a69e968304db3f9d019bcebfd978288",
    "observations": "43abd90fbad6f8ecee91c26051acda7cc8de04c08de4519a5b079e9c02baa051",
    "rewards": "c243715fc5eae09360b243bf35894cde5a10275eb70858c007b9feb781ac5c37",
    "terminal": "017ce657a40f84bd79162370ac013c9117c646d5e8fe482016dd5777ea0ae178",
    "occupancy": "f86035a27f2e7152ab8aeda424ba58ca2391cd29268a28ccb08190b237e6e2a6",
}


def digest_row(digest, row):
    encoded = json.dumps(
        row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    digest.update(encoded.encode("utf-8"))


def occupancy_record(controller, previous, post_tick):
    """Read accepted and ongoing Blue actions for the test only."""
    owners = {}
    targets = {}
    for owner in OWNERS:
        starting = previous[owner] is None
        pending = previous[owner] or controller.actions_in_progress.get(owner)
        action = pending["action"] if pending is not None else controller.action[owner][0]
        family = type(action).__name__
        owners[owner] = [family, starting]
        if starting and family == "Analyse":
            targets[owner] = action.hostname
    return {"post_tick": post_tick, "owners": owners, "analyse_targets": targets}


class EpisodeParity(unittest.TestCase):
    def test_original_episode(self):
        self.assertEqual(
            os.environ.get("PYTHONHASHSEED"),
            "0",
            "Set PYTHONHASHSEED=0 before starting the Python interpreter.",
        )
        team = create_team(
            env_seed=ENV_SEED, policy_seed=POLICY_SEED, global_seed=GLOBAL_SEED, source_zone=False
        )
        observations = team.reset(ENV_SEED)
        self.assertEqual(set(observations), set(OWNERS))
        controller = team.wrapper.env.environment_controller
        signatures = {key: hashlib.sha256() for key in REFERENCE}
        total_reward = 0

        for tick in range(TRANSITIONS):
            actions = team.decide(observations)
            for owner in OWNERS:
                raw = team.agents[owner].adapter.ledger.raw_receipts[-1]["raw"]
                digest_row(signatures["observations"], [tick, owner, raw])

            previous = {owner: controller.actions_in_progress.get(owner) for owner in OWNERS}
            observations, rewards, terminated, truncated, _ = team.step(actions)
            self.assertEqual(controller.step_count, tick + 1)
            self.assertFalse(team.wrapper.failed)
            record = occupancy_record(controller, previous, tick + 1)
            digest_row(signatures["occupancy"], record)

            # All five rewards are replicas of a single team reward.
            components = team.reward_components[OWNERS[0]]
            digest_row(signatures["rewards"], [tick + 1, components])
            total_reward += sum(components.values())
            for owner in OWNERS:
                self.assertEqual(terminated[owner], tick == TRANSITIONS - 1)
                self.assertFalse(truncated[owner])
                self.assertEqual(team.reward_components[owner], components)
                self.assertEqual(rewards[owner], sum(components.values()))
                acknowledged = team.agents[owner].cached_decision
                self.assertTrue(acknowledged["transport_acknowledged"])
                digest_row(
                    signatures["controls"],
                    [tick, owner, acknowledged["descriptor"], acknowledged["message_byte"]],
                )

        team.finish(observations)
        for owner in OWNERS:
            raw = team.agents[owner].adapter.ledger.raw_receipts[-1]["raw"]
            digest_row(signatures["terminal"], [TRANSITIONS, owner, raw])

        for key, digest in signatures.items():
            with self.subTest(stream=key):
                self.assertEqual(digest.hexdigest(), REFERENCE[key])
        self.assertEqual(total_reward, -156)
