# ReCAP — Response-first, Coverage-aware Patrol

[한국어 사용 설명서](docs/MANUAL_KO.md) · [Python example](examples/run_team.py) · [Policy reference](docs/POLICY.md)

ReCAP is a rule-based Blue team for the [CAGE Challenge 4 Enterprise simulator](https://github.com/cage-challenge/cage-challenge-4). Each of five defenders responds to local evidence, reserves time to reopen required communication paths, and uses eligible idle decisions for inspection. Patrol prioritizes uninspected hosts and then the oldest completed inspection.

The package runs on a CPU. It requires no training data, checkpoint or private experiment directory.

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

```bash
python -m unittest discover -s tests -v
PYTHONHASHSEED=0 python -m unittest discover -s tests -p parity_episode.py -v
```

The first command runs fast, simulator-independent unit tests. The second replays one full technical fixture and compares five SHA-256 digests with the research implementation. It covers the five owners' observations, controls and messages, simulator-side action occupancy and inspection targets, reward components and terminal observations.

To print the fixture's summary directly, run

```bash
PYTHONHASHSEED=0 python -m recap --seed 1011898873 --policy-seed 1711983438 --global-seed 1984927156
```

The reference episode has a team return of **−156**, 1,092 Analyse starts and 48 Restore starts. This seed is a regression fixture, separate from the evaluation sample used to estimate performance.

## Troubleshooting

- **Missing CybORG**. Activate the same virtual environment used for installation, run the setup script and restart Python. An unrelated package with the same import name is incompatible.
- **Wrong revision or package path**. Use a clean checkout and inspect `python -c "import CybORG; print(CybORG.__file__)"`. An existing `PYTHONPATH` entry may take precedence.
- **Unexpected regression result**. Verify the Python version, fixed Git revision and three seeds. Run the full test in a new process with `PYTHONHASHSEED=0`. The expected digests live in [the fixture](tests/parity_episode.py).
- **No GitHub access**. Supply a previously obtained checkout with `--source`. Python package dependencies must also be available locally or from your package index.

## Repository guide

| File | Responsibility |
|---|---|
| [runner.py](src/recap/runner.py) | Scenario factory, CLI, episode summaries |
| [adapter.py](src/recap/adapter.py) and [transport](src/recap/transport/) | Five-agent lifecycle, local observation ledgers, legal actions and messages |
| [controller.py](src/recap/controller.py) | Scheduling, completion history, patrol selection and acknowledgements |
| [response.py](src/recap/response.py) | Post-restoration evidence and single-use reports |
| [defense](src/recap/defense/) and [bridge.py](src/recap/bridge.py) | Evidence, phase timing, response priorities and validation |

CAGE4 is obtained separately and is distributed under its [upstream license](https://github.com/cage-challenge/cage-challenge-4/blob/8c3c50ca54b176c2de199847944e8dcc035497e3/LICENSE.txt).
