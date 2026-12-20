# ReCAP — Response-first, Coverage-aware Patrol

[Reproduce the paper](reproduction/README.md) · [Python example](examples/run_team.py) · [Policy reference](docs/POLICY.md)

ReCAP is a rule-based Blue team for the [CAGE Challenge 4 Enterprise simulator](https://github.com/cage-challenge/cage-challenge-4). Each of five defenders responds to local evidence, reserves time to reopen required communication paths, and uses eligible idle decisions for inspection. Patrol prioritizes uninspected hosts and then the oldest completed inspection.

The package runs on a CPU. It requires no training data, checkpoint or private experiment directory.

## ReCAP 1.1.0 and the paper

This release accompanies *ReCAP: Evidence-Guided Host Restoration for Attack Delay and Mission Availability*. A successful restoration starts a new evidence cycle while preserving the time of the last completed inspection. The agent can act on a file confirmed after recovery even if it encountered that file in a previous cycle.

The policy version remains 1.1.0. The accompanying analysis on this branch also covers the Direct only baseline and mission continuity in the final paper. Use this branch for those results. The original v1.1.0 tag predates the added records.

This version also resolves a previously unidentified source zone when a new scan matches exactly one direction in the owner's public action labels. The decision uses the same priority, freshness and mission-traffic rules as the other direction evidence. Version 1.0.0 omitted this step. The [policy reference](docs/POLICY.md) describes how to reproduce the earlier behavior.

| Task | Inputs | Instructions |
|---|---|---|
| Recalculate Tables 7–9 and Figures 2–5 | Included per-episode data, Python 3.12 | [Statistical analysis and plots](reproduction/README.md) |
| Check a simulated episode and its actions | Python 3.10, pinned CAGE4 | [Episode checks](#check-reproducibility) |
| Run the five-agent policy with other seeds | Python 3.10, pinned CAGE4 | [Quick start](#quick-start) |

Use separate environments for the simulator and the statistical analysis. The CAGE4 wrapper for public action labels imports RLlib and visualization packages, which the simulator environment installs. No model fitting is required.

## Quick start

Use **Python 3.10** and Git on Linux or WSL2. Start in the directory containing `pyproject.toml`.

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
python scripts/setup_cage4.py
PYTHONHASHSEED=0 python -m recap --seed 42 --steps 8
```

The setup script fetches [the pinned upstream revision](https://github.com/cage-challenge/cage-challenge-4/tree/8c3c50ca54b176c2de199847944e8dcc035497e3) into `.deps/cage-challenge-4`. It verifies the revision and registers its source directory in the active virtual environment's `recap_cage4.pth`. Keep the checkout in place. If you already have a clean Git checkout at this revision, use the following command in place of the setup step.

```bash
python scripts/setup_cage4.py --source /absolute/path/to/cage-challenge-4
```

The eight-transition check should emit a JSON object with `"complete": false`, `"transitions": 8` and **40** occupied agent-ticks in total. Gym may print a maintenance notice on stderr. The CLI writes its JSON summary to stdout.

## Run a full episode

```bash
PYTHONHASHSEED=0 python -m recap --seed 42
PYTHONHASHSEED=0 python examples/run_team.py
```

Each command runs a separate episode. The default scenario has 500 observation positions and 499 transitions. `--steps N` stops after a prefix of that scenario. It does not rescale its mission phases. A full run uses all 2,495 Blue agent-ticks.

| Output | Interpretation |
|---|---|
| `seeds` | Environment, per-owner policy base and global random seeds |
| `team_return` | Sum of the single shared Blue reward over all transitions actually run |
| `official_example_return` | Return following the pinned evaluation example, excluding the final transition. Null on partial runs |
| `action_starts` | Number of acknowledged starts by action family |
| `occupied_agent_ticks` | Time attributed to each family, including continuations |

The simulator replicates the Blue reward for all five agents. The runner counts it once per transition. Starts and occupancy differ for multi-tick actions. The summary covers this run only.

`--seed` controls the environment and the draw used to break patrol ties. `--policy-seed` records consecutive owner seeds for compatibility with the study. Changing this option alone does not change patrol choices in the CLI. `--global-seed` initializes Python and NumPy. Both optional seeds default to `--seed`. For reproducibility, set `PYTHONHASHSEED` before starting Python and use a fresh process per episode.

## Use the team in Python

```python
from recap.runner import create_team

team = create_team(env_seed=42, policy_seed=42, global_seed=42)
observations = team.reset(42)
while True:
    actions = team.decide(observations)
    observations, rewards, terminated, truncated, info = team.step(actions)
    if any(truncated.values()):
        raise RuntimeError("Unexpected truncation")
    if all(terminated.values()):
        team.finish(observations)
        break
```

To supply an existing compatible Enterprise environment, call `from recap import build_team` and construct `team = build_team(env, policy_seed=42, base_seed=42, horizon=500)` before reset. Set `base_seed` to the environment seed for the published tie-breaking convention. Use a fresh team for each episode. Pass the exact decision map to `team.step` so the wrapper can transmit the messages and acknowledge each action. The [integration example](examples/run_team.py) shows how to count starts and read the shared reward.

## Check reproducibility

Run these from the repository root in the simulator environment.

```bash
python -m unittest discover -s tests -v
PYTHONHASHSEED=0 python scripts/replay.py TEST001
PYTHONHASHSEED=0 python scripts/replay.py TEST121 --arm DIRECT
PYTHONHASHSEED=0 python scripts/replay.py R87054
PYTHONHASHSEED=0 python scripts/replay.py R87061 --arm O0
PYTHONHASHSEED=0 python scripts/replay.py R87061 --arm HISTORY
PYTHONHASHSEED=0 python scripts/patrol_checks.py TEST001 --case D8
```

Each replay runs 499 transitions and returns a nonzero exit code if a checked outcome or the digest of the five agents' actions and messages differs from the archived record. For Direct only and ReCAP on the primary seeds, replay also checks availability at every transition. The observer measures simulator outcomes separately. Its results never enter policy inputs.

| Episode | Expected result |
|---|---|
| TEST001, ReCAP | Five Block starts, one Allow, 45 Restore starts, reward −100 |
| TEST121, Direct only | No patrol, 465 confirmed available ticks, 33 unavailable, one unassessed at tick 335 |
| R87054, ReCAP | Successful Impacts at ticks 110 and 253, nine unavailable ticks |
| R87061, O0 | Second Impact at tick 298, weighted local-work loss 263 |
| R87061, History | Second Impact at tick 298, weighted local-work loss 141 |

See the [study guide](reproduction/README.md) for the full seed lists, policy contrasts, randomized replicates, comparison data and bootstrap calculations. External policy means use the included records. New simulations of those policies require their separate implementations and checkpoints.

The earlier technical regression fixture uses `source_zone=False` and an independent seed outside the paper samples. Run it separately.

```bash
PYTHONHASHSEED=0 python -m unittest discover -s tests -p parity_episode.py -v
```

## Troubleshooting

- **Missing CybORG**. Activate the same virtual environment used for installation, run the setup script and restart Python. An unrelated package with the same import name is incompatible.
- **Wrong revision or package path**. Use a clean checkout and inspect `python -c "import CybORG; print(CybORG.__file__)"`. An existing `PYTHONPATH` entry may take precedence.
- **Unexpected regression result**. Verify the Python version, fixed Git revision and three seeds. Run the full test in a new process with `PYTHONHASHSEED=0`. The paper control digests are in [episodes.csv](reproduction/data/episodes.csv) and [direct_only.csv](reproduction/data/direct_only.csv). The [legacy fixture](tests/parity_episode.py) has its own digests.
- **No GitHub access**. Supply a previously obtained checkout with `--source`. Python package dependencies must also be available locally or from your package index.

## Repository guide

| File | Responsibility |
|---|---|
| [study](src/recap/study) | Research-only controls, mission and event measurement |
| [runner.py](src/recap/runner.py) | Scenario factory, CLI, episode summaries |
| [adapter.py](src/recap/adapter.py) and [transport](src/recap/transport/) | Five-agent lifecycle, local observation ledgers, legal actions and messages |
| [controller.py](src/recap/controller.py) | Scheduling, completion history, patrol selection and acknowledgements |
| [response.py](src/recap/response.py) | Post-restoration evidence and single-use reports |
| [defense](src/recap/defense/) and [bridge.py](src/recap/bridge.py) | Evidence, phase timing, response priorities and validation |

CAGE4 is obtained separately and is distributed under its [upstream license](https://github.com/cage-challenge/cage-challenge-4/blob/8c3c50ca54b176c2de199847944e8dcc035497e3/LICENSE.txt).
