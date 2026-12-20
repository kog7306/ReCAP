"""Connect five independent ReCAP policies to a CAGE4 Enterprise environment.

Only this team-level transport sees the complete action map. Each decision
receives a single owner's native observation, permissions and local history.
"""

from copy import deepcopy

from .controller import PatrolPolicy
from .transport.deployment_wrapper import DeploymentWrapper
from .transport.lawful_adapter import LawfulAdapter
from .transport.message_codec import AGENTS, bits


class DefenderAgent:
    """One owner's decision and acknowledgement state for a single episode."""

    def __init__(self, owner, seed, *, base_seed, episode_id, horizon):
        self.owner = owner
        self.horizon = horizon
        self.core = PatrolPolicy(
            owner=owner,
            seed=seed,
            base_seed=base_seed,
            episode_id=episode_id,
            horizon=horizon,
        )
        self.adapter = LawfulAdapter(owner, horizon=horizon)
        self.expected_tick = 0
        self.last_tick = -1
        self.initialized = False
        self.failed = False
        self.terminal_recorded = False
        self.cached_native_action = None
        self.cached_decision = None

    def reset(self, initial_observation, action_space):
        if self.initialized:
            raise RuntimeError("Build a fresh agent for each episode")
        self.adapter.reset(initial_observation, action_space)
        self.initialized = True

    def _prepare(self, observation, action_space):
        if not self.initialized or self.failed or self.terminal_recorded:
            raise RuntimeError("Expected a live, initialized Blue agent")
        return self.adapter.packet(observation, action_space, tick=self.expected_tick)

    def get_action(self, observation, action_space):
        """Return the same native action if queried twice before the step."""
        try:
            packet = self._prepare(observation, action_space)
            if packet["ownstate"]["terminal"]:
                raise RuntimeError("The terminal observation has no next action")
            if self.last_tick == self.expected_tick:
                return self.cached_native_action

            proposal = self.core.propose(packet, self.adapter.ledger.history_view())
            if proposal["owner"] != self.owner or proposal["tick"] != self.expected_tick:
                raise ValueError("The policy proposed a different owner or tick")
            action = self.adapter.commit(proposal["candidate_key"], proposal["message_byte"])
            self.cached_decision = {**proposal, "transport_acknowledged": False}
            self.cached_native_action = action
            self.last_tick = self.expected_tick
            return action
        except Exception:
            self.failed = True
            raise

    def set_tick(self, tick):
        """Acknowledge a submitted action after parallel_step returns."""
        if self.failed or self.last_tick != self.expected_tick:
            raise RuntimeError("Missing decision for the current tick")
        if tick != self.expected_tick + 1 or tick >= self.horizon:
            raise ValueError("Expected the next observation tick")
        decision = self.cached_decision
        self.core.commit(self.expected_tick, decision["candidate_key"], decision["message_byte"])
        decision["transport_acknowledged"] = True
        self.expected_tick = tick

    def send_messages(self):
        if self.failed or self.last_tick != self.expected_tick:
            raise RuntimeError("Missing decision for the current tick")
        return bits(self.cached_decision["message_byte"])

    def observe_terminal(self, observation, action_space):
        if self.expected_tick != self.horizon - 1:
            raise RuntimeError("The final observation has not yet arrived")
        packet = self._prepare(observation, action_space)
        self.core.observe_terminal(packet, self.adapter.ledger.history_view())
        self.terminal_recorded = True

    def decision_record(self):
        """Return a detached audit record for the latest action and its input."""
        if self.cached_decision is None:
            raise RuntimeError("No previous action")
        return {
            "raw_receipt": deepcopy(self.adapter.ledger.raw_receipts[self.last_tick]),
            "actual": deepcopy(self.cached_decision),
        }


class ReCAPTeam:
    """Manage a single episode. Build a fresh team before each reset."""

    def __init__(
        self, env, *, policy_seed, episode_id="recap", horizon=500, base_seed=None, source_zone=True
    ):
        if type(source_zone) is not bool:
            raise ValueError("source_zone must be a boolean")
        self.source_zone = source_zone
        if type(horizon) is not int or not 3 <= horizon <= 500:
            raise ValueError("The CAGE4 horizon must be an integer between 3 and 500")
        if type(policy_seed) is not int or (base_seed is not None and type(base_seed) is not int):
            raise ValueError("Use integer policy and patrol seeds")
        if not isinstance(episode_id, str) or not episode_id:
            raise ValueError("Provide a nonempty episode identifier")
        if base_seed is None:
            base_seed = policy_seed
        self.agents = {
            owner: DefenderAgent(
                owner,
                policy_seed + index,
                base_seed=base_seed,
                episode_id=episode_id,
                horizon=horizon,
            )
            for index, owner in enumerate(AGENTS)
        }
        self.wrapper = DeploymentWrapper(env, self.agents)

    def reset(self, seed=None):
        """Reset the simulator and return the five Blue observations."""
        observations, _ = self.wrapper.reset(seed=seed)
        if self.source_zone:
            from CybORG.Agents.Wrappers.BlueFixedActionWrapper import BlueFixedActionWrapper

            # Read only the public action labels for each owner. The wrapper
            # must use the episode just initialized, without a second reset.
            fixed = BlueFixedActionWrapper(self.wrapper.env)
            for owner, agent in self.agents.items():
                agent.core.bridge.memory.bind_action_labels(fixed.action_labels(owner))
        return observations

    def decide(self, observations):
        """Choose one native action per owner using that owner's local inputs."""
        if set(observations) != set(AGENTS):
            raise ValueError("Expected exactly the five Blue observations")
        return {
            owner: self.agents[owner].get_action(
                observations[owner], self.wrapper.action_space(owner)
            )
            for owner in AGENTS
        }

    def step(self, actions):
        """Advance once, returning observations, rewards, termination, truncation and info."""
        return self.wrapper.step(actions)

    def finish(self, observations):
        """Record each owner's terminal observation without taking another action."""
        if not self.wrapper.closed or self.wrapper.failed:
            raise RuntimeError("Expected a completed episode")
        if set(observations) != set(AGENTS):
            raise ValueError("Expected exactly the five terminal Blue observations")
        for owner, agent in self.agents.items():
            agent.observe_terminal(observations[owner], self.wrapper.action_space(owner))

    @property
    def reward_components(self):
        """Latest per-owner team reward replicas, available only to the caller."""
        return self.wrapper.last_official_reward_components


def build_team(
    env, *, policy_seed, episode_id="recap", horizon=500, base_seed=None, source_zone=True
):
    """Build an uninitialized ReCAP team for an Enterprise scenario.

    Set horizon to the scenario's steps parameter. Each agent receives
    policy_seed plus its zero-based index. Patrol ties use base_seed, which
    defaults to policy_seed. The reference evaluations set base_seed to the
    environment seed and use 500 steps (499 action decisions per owner).
    Set source_zone=False to reproduce version 1.0.0 without inferring
    incoming directions for scans with unidentified remote hosts.
    """
    return ReCAPTeam(
        env,
        policy_seed=policy_seed,
        base_seed=base_seed,
        episode_id=episode_id,
        horizon=horizon,
        source_zone=source_zone,
    )
