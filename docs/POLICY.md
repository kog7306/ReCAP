# Policy and integration reference

ReCAP (Response-first, Coverage-aware Patrol) chooses one feasible control and one eight-bit message per Blue owner at each decision. The package implements the fixed five-owner CAGE4 Enterprise policy used in the reference run. No policy fitting or model download occurs.

## Decision order

Each owner's local adapter turns its current permitted observation and action space into a menu. A host target must belong to that owner and a new action must fit before the end of the episode. The controller reads the owner's action history and the messages that the simulator delivered to it. The runner receives team rewards after the step and keeps them out of the policy input.

1. **Continue an existing commitment.** Update observations during busy ticks. The transport sends a Sleep placeholder while the simulator completes its pending action. The occupancy log attributes those ticks to the pending action.
2. **Release required communication paths.** Reopen paths required by the current phase. Before the next phase, reserve one free action opportunity per required release. The reservation also constrains new multi-tick actions.
3. **Respond to evidence.** Evaluate strong evidence for Restore, a previously analysed process batch for Remove, and weak evidence for a directed Analyse. The policy also considers a permitted zone block and initial server decoys. Only a confirmed successful Restore begins a new evidence epoch for its host.
4. **Patrol when eligible.** If the selected action would be Sleep, a patrol may replace it. Pending weak evidence, a release obligation or insufficient remaining time can prevent a patrol. Each additional patrol start imposes a four-tick cooldown on that host for additional patrols.
5. **Commit.** Accept the dispatched control and message once. Subsequent observations determine whether a matching action completed. The last inspection time advances on a matched Analyse completion, including a response-led inspection.

## Traffic evidence

On reset, each owner receives the subnet ranges printed in its CAGE4 traffic action labels. A new scan with a known remote host uses the regular host association. If the remote host is unidentified, the policy compares its remote address with the labeled subnet ranges for that destination. A unique match updates only the time of evidence for the incoming direction. It cannot trigger host restoration on its own. Self-connections and remote port 8800 are excluded. Duplicate observations do not extend the evidence lifetime.

Blocking requires a permitted control for a currently disallowed direction and timely evidence. If the direction is required in the next phase, the scheduler reserves a slot to reopen it. In the TEST001 replay the agent receives the observation at tick 163, blocks Contractor to Restricted A at tick 168 and starts Allow at tick 333. Reopening completes at the tick 334 boundary.

## Inspection order

Among eligible Analyse targets, a never-inspected host has completion time −1. Choose uniformly among the hosts with the smallest completion time. The controller orders tied targets canonically and seeds the draw from the environment seed, owner, dispatch phase and tick. A fixed compatibility string keeps those draws aligned with the original implementation.

For example, at tick 22 a host inspected at tick 12 has priority over one inspected at tick 17. An uninspected eligible host takes priority over both. The mechanism prioritizes the least recently completed inspection at a patrol opportunity. Actual elapsed time between inspections depends on response demand and action durations.

## Reconfirmed evidence

A matched successful Restore clears the prior report epoch for the target. A later successful Analyse may return qualifying files. Only a report bound to the inspected host with a corresponding observation signature can contribute to another Restore. A report remains fresh for an age of at most eight ticks. On an acknowledged Restore start the current eligible reports are marked consumed. Seeing the same identity in that epoch refreshes its time while retaining the consumed flag.

## Lifecycle

| API | Contract |
|---|---|
| `create_team(env_seed, policy_seed, global_seed, *, source_zone=True)` | Construct the fixed native environment and five agents before reset. |
| `build_team(env, *, policy_seed, base_seed=None, horizon=500, source_zone=True)` | Bind to a compatible environment. The reference convention is `base_seed=env_seed`. Omitting it uses the policy seed. |
| `team.reset(seed)` | Initialize one episode and return each owner's observation. |
| `team.decide(observations)` | Return the native action map. Repeating with identical inputs before a step reuses the decision. |
| `team.step(actions)` | Submit the unchanged actions and messages together, acknowledge the step and return observations, rewards, terminated, truncated and info. |
| `team.finish(observations)` | Record the final observations and the actions that completed there. |
| `team.agents[owner].decision_record()` | Inspect a detached copy of the latest local receipt and decision for logging. |

An interrupted episode should be discarded and restarted with a new team. The included runner stops a short preview without pretending it reached the terminal observation. A full example is available in [run_team.py](../examples/run_team.py).

## Reproducibility

Use the default `source_zone=True` to reproduce the paper. For the 1.0.0 technical fixture pass `source_zone=False` to `build_team` or `create_team`. This switch changes the handling of unresolved scan sources. In contrast, the study's O0 control retains source-zone inference and suppresses only the additional use of post-restoration findings. At both O0 and O1 a previously unseen file may still support a direct response.

The [study scripts](../reproduction/README.md) run internal comparisons with an independent evaluator. Each comparison keeps the same three episode seeds. Intermediate admission experiments use three replicates with a shared deterministic draw per host and restoration cycle. Policy inputs never include evaluator state, outcome summaries or reference digests.
