"""Submission transport only. Never pass a joint observation to any actor."""

from .message_codec import AGENTS, bits, to_byte


class DeploymentWrapper:
    """Submit five independently chosen decisions in one synchronous simulator step."""

    def __init__(self, env, agents):
        if set(agents) != set(AGENTS):
            raise ValueError("five independently stateful Blue agents required")
        self.env = env
        self.policy_agents = agents
        self.tick = -1
        self.last_submitted_messages = None
        self.last_official_reward_components = None
        self.closed = False
        self.failed = False
        self.invalid_agents = []

    def action_space(self, agent):
        if agent not in AGENTS:
            raise ValueError("own Blue action-space only")
        return self.env.get_action_space(agent)

    def reset(self, *, seed=None, **kwargs):
        if self.tick >= 0:
            raise RuntimeError("Use a fresh ReCAP team for each episode")
        if kwargs:
            raise TypeError("unregistered reset options")
        # Native reset(None) returns truth. Discard it; fetch each own observation.
        self.env.reset(seed=seed)
        self.tick = 0
        observations = {a: self.env.get_observation(a) for a in AGENTS}
        for agent in AGENTS:
            self.policy_agents[agent].reset(observations[agent], self.action_space(agent))
        self.last_submitted_messages = None
        self.last_official_reward_components = None
        self.closed = False
        self.failed = False
        self.invalid_agents = []
        return observations, {a: {} for a in AGENTS}

    def step(self, actions):
        if self.closed or self.failed:
            raise RuntimeError("episode ended or failed; build a fresh ReCAP team")
        try:
            if self.tick < 0 or type(actions) is not dict or set(actions) != set(AGENTS):
                raise ValueError("one complete Blue action map after reset")
            for owner in AGENTS:
                agent = self.policy_agents[owner]
                if agent.last_tick != self.tick or agent.expected_tick != self.tick:
                    raise ValueError("all agents must decide at the same current transport tick")
                if actions[owner] is not agent.cached_native_action:
                    raise ValueError(
                        "submitted action differs from the exact cached local decision"
                    )
            submitted = {a: bits(to_byte(self.policy_agents[a].send_messages())) for a in AGENTS}
            observations, rewards, dones, info = self.env.parallel_step(
                actions=actions, messages=submitted
            )
            self.last_submitted_messages = submitted
            self.tick += 1
            for agent in AGENTS:
                self.policy_agents[agent].set_tick(self.tick)
            own_obs = {a: observations[a] for a in AGENTS}
            # Match the vendor Submission evaluation contract. Detached reward
            # components remain an evaluator sidecar, never a policy observation.
            self.last_official_reward_components = {a: rewards[a] for a in AGENTS}
            own_rewards = {
                a: sum(rewards[a].values()) if isinstance(rewards[a], dict) else rewards[a]
                for a in AGENTS
            }
            terminal = {a: bool(dones[a]) for a in AGENTS}
            self.invalid_agents = [a for a in AGENTS if self.policy_agents[a].failed]
            self.failed = bool(self.invalid_agents)
            self.closed = self.failed or all(terminal.values())
            own_info = {a: dict(info.get(a, {})) for a in AGENTS}
            if self.failed:
                raise RuntimeError(f"Failed Blue agents: {self.invalid_agents}")
            return own_obs, own_rewards, terminal, {a: False for a in AGENTS}, own_info
        except Exception:
            self.failed = True
            raise
