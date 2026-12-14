"""Example of the team API, using only public Blue observations at decision time."""

from collections import Counter

from recap.runner import create_team


def main():
    seed = 42
    team = create_team(env_seed=seed, policy_seed=seed, global_seed=seed)
    observations = team.reset(seed)
    starts = Counter()
    total_reward = 0.0
    while True:
        actions = team.decide(observations)
        observations, rewards, terminated, truncated, _ = team.step(actions)
        # Each Blue owner receives the same team reward.
        total_reward += rewards["blue_agent_0"]
        for agent in team.agents.values():
            action = agent.cached_decision["descriptor"]
            if action["mode"] == "START":
                starts[action["family"]] += 1
        if any(truncated.values()):
            raise RuntimeError("The simulator truncated the episode")
        if all(terminated.values()):
            team.finish(observations)
            break
    print("Team return including the terminal transition", total_reward)
    print("Action starts", dict(starts))


if __name__ == "__main__":
    main()
