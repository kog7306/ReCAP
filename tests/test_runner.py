"""Exercise accounting without requiring the simulator or a model download."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from recap import runner
from recap.transport.message_codec import AGENTS


def two_step_team():
    """Five owners each start and complete one Analyse over two transitions."""
    team = Mock()
    team.agents = {owner: SimpleNamespace() for owner in AGENTS}
    team.reset.return_value = {owner: {} for owner in AGENTS}
    team.decide.return_value = {owner: object() for owner in AGENTS}

    def step(actions):
        if actions is not team.decide.return_value:
            raise AssertionError("The runner must pass through the chosen actions")
        last = team.step.call_count == 2
        for agent in team.agents.values():
            agent.cached_decision = {
                "transport_acknowledged": True,
                "descriptor": {"family": "Analyse", "mode": "CONTINUE" if last else "START"},
            }
        rewards = dict.fromkeys(AGENTS, -3 if last else -2)
        return (
            team.reset.return_value,
            rewards,
            dict.fromkeys(AGENTS, last),
            dict.fromkeys(AGENTS, False),
            {},
        )

    team.step.side_effect = step
    return team


class SummaryTests(unittest.TestCase):
    seeds = {"env_seed": 1, "policy_seed": 2, "global_seed": 3}

    def test_shared_reward_and_ongoing_actions(self):
        team = two_step_team()
        with (
            patch.object(runner, "TRANSITIONS", 2),
            patch.object(runner, "create_team", return_value=team) as factory,
        ):
            result = runner.run_episode(**self.seeds, steps=2)
        factory.assert_called_once_with(**self.seeds)
        team.finish.assert_called_once()
        self.assertTrue(result["complete"])
        self.assertEqual(result["team_return"], -5)
        self.assertEqual(result["official_example_return"], -2)
        self.assertEqual(result["action_starts"], {"Analyse": 5})
        self.assertEqual(result["occupied_agent_ticks"], {"Analyse": 10})

    def test_preview_is_not_an_episode_score(self):
        team = two_step_team()
        with patch.object(runner, "create_team", return_value=team):
            result = runner.run_episode(**self.seeds, steps=1)
        team.finish.assert_not_called()
        self.assertFalse(result["complete"])
        self.assertIsNone(result["official_example_return"])
        self.assertEqual(result["team_return"], -2)
        self.assertEqual(sum(result["occupied_agent_ticks"].values()), 5)

    def test_invalid_horizon_is_rejected_before_setup(self):
        with patch.object(runner, "create_team") as factory:
            for steps in (0, -1, 500, True, 2.5):
                with self.subTest(steps=steps), self.assertRaises(ValueError):
                    runner.run_episode(**self.seeds, steps=steps)
            factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
