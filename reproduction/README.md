# Reproducing the ReCAP results

This directory contains the per-episode measurements used for Figures 2–5 and Tables 7–9. The analysis runs offline from [data/](data/). The separate CAGE4 runner can check individual defense decisions against these measurements. The analysis never sends evaluation data back to the agents.

## Generate the tables and figures

From the repository root, use a **separate Python 3.12 environment** for analysis. The CAGE4 runtime uses Python 3.10 and an older NumPy version.

```bash
python3.12 -m venv .venv-analysis
.venv-analysis/bin/python -m pip install -r reproduction/requirements.txt
.venv-analysis/bin/python reproduction/reproduce.py --output runs/reproduction
.venv-analysis/bin/python reproduction/test_results.py
```

Use `--tables-only` to skip rendering. The script verifies the CSV checksums before reading the records. It checks paired initial states, replicate counts, horizon censoring, loss components and restoration occupancy. It writes analysis results with up to 12 significant digits in CSV files. Figures use Matplotlib with regular-weight labels, 600 dpi PNG and vector PDF output. Installed fonts may change text spacing.

| Output | Contents |
|---|---|
| `table7.csv` | The integrated contrast on 192 primary seeds followed by four contrasts on 320 independent seeds. Each row gives one outcome, the interval family size, 95% limits and unadjusted 90% limits. |
| `table8.csv` | ReCAP minus the History and Random mixtures, their control shares in percent and simultaneous 95% limits. |
| `table9.csv` | Descriptive means of ReCAP and six released policies on the same 192 primary seeds. |
| `means.csv` | Means by cohort and policy, including both restricted event times, work loss, occupancy and continuity. |
| `checks.json` | Candidate selection, nondominance, paired outcomes, reopening deadlines, reinspection, controlled delays and restoration decisions. |
| `cost_equivalence.csv`, `fixed_controls.csv` | Unadjusted policy comparisons before mixing. Cost equivalence uses a paired 90% interval within ±1 point. |
| `mixtures.csv`, `incidence.csv` | Matched mean outcomes and cumulative incidence of the second Impact from tick 0 to 499. |
| `endpoint_bootstrap.csv` | Secondary 95% paired percentile intervals for ReCAP minus zero admission. |
| `availability_sensitivity.csv` | Paired availability differences and adjusted intervals under each assumption for the unassessed transition. |
| `figure2.csv` | Counts without a second successful Impact and counts with confirmed service at each of 499 ticks, by policy. |
| `continuity.csv`, `rq2.csv` | Time series and joint outcomes at ticks 167, 334 and 499, including bounds for incomplete observations. |
| `figure2` through `figure5` | Time profiles, evidence admission, mission protection and cost-matched outcomes in the paper’s numbering. |

### Direct only and mission continuity

Direct only retains responses to direct indicators, including restoration, and the same rules for mission traffic. It disables both idle patrol and follow-up restoration based on post-restoration reports. The zero-admission control O0 retains patrol. Use DIRECT for the first comparison in Table 7 and O0 for the evidence-admission comparisons.

[direct_only.csv](data/direct_only.csv) contains 192 Direct only episodes paired with the primary ReCAP rows in [episodes.csv](data/episodes.csv). The reset digests must agree within every pair. [availability_paths.csv](data/availability_paths.csv) gives one string per policy and primary seed. Read each string as text. Positions 1–499 represent successive transitions. A 1 indicates confirmed service, a 0 indicates an outage and a question mark denotes an unassessed transition. Figure 2 uses confirmed uptime and the common denominator of 192 episodes at each tick.

An episode may regain service after an interruption. The joint outcome in Eq. (4.8) requires service at **every** transition through the specified tick and fewer than two successful Impacts by that tick. TEST121 under Direct only had a missing observation at tick 335 after 33 unavailable ticks. Treating this observation as available or unavailable gives the same joint counts.

| Through tick | Direct only | ReCAP | Difference in episodes |
|---:|---:|---:|---:|
| 167 | 99/192 (51.56%) | 111/192 (57.81%) | +12 |
| 334 | 79/192 (41.15%) | 103/192 (53.65%) | +24 |
| 499 | 56/192 (29.17%) | 100/192 (52.08%) | +44 |

In Table 7, ReCAP minus Direct only yields +47.27 ticks to the second Impact (RMST), +9.163 percentage points of availability, −94.01 weighted work-loss points and +5.84 defense-cost points. Delay and availability share a Bonferroni family of size two. Loss and cost use nominal 95% intervals.

### Check individual simulations

Use the **simulator environment** set up in the [repository README](../README.md). Each command starts a fresh Python process. These examples cover ordinary ReCAP, Direct only, a randomized intermediate admission decision, the fixed History control and a controlled eight-tick delay.

```bash
PYTHONHASHSEED=0 python scripts/replay.py TEST001 --arm O1
PYTHONHASHSEED=0 python scripts/replay.py TEST121 --arm DIRECT
PYTHONHASHSEED=0 python scripts/replay.py R87001 --arm A50 --rep 1
PYTHONHASHSEED=0 python scripts/replay.py R87061 --arm HISTORY
PYTHONHASHSEED=0 python scripts/patrol_checks.py TEST001 --case D8
```

For a primary seed, DIRECT and O1 also check the entire sequence in availability_paths.csv. DIRECT uses replicate 0. No Direct only observations were collected on the independent seeds.

The seed ID is part of the randomization key. Keep the recorded ID, all three seed values and the replicate index together. The `action` column is a SHA-256 digest of controls and message bytes over the episode, in tick and agent order. The expected record for TEST001 with ReCAP has five traffic blocks, one reopening and 45 restorations. Use the public evaluator's final-transition convention when comparing rewards. The full-horizon total loss includes the final transition.

## Experiment design and files

[seeds.csv](data/seeds.csv) lists 192 primary and 320 independent seed triplets. The primary cohort informed admission selection. All four settings on the independent cohort were evaluated after that selection. The 192 Direct only episodes are stored separately and are additional to the counts below. [episodes.csv](data/episodes.csv) contains 5,376 internal policy observations, counting the ReCAP and zero-admission endpoints only once per seed. Of these rows, 188 reuse an identical ReCAP trajectory for the restricted Plus rule, leaving 5,188 distinct source records. The two cohorts are analyzed separately.

| Arm | Decision | Replicate index |
|---|---|---|
| DIRECT | Retain direct response and traffic management. Omit idle patrol and evidence-based follow-up restoration. Primary cohort only. | 0 |
| O0 | Keep direct responses and patrol. Exclude post-restoration reports from the extra Restore choice. | 0 |
| A25, A50, A75 | Admit reports with probability 0.25, 0.50 or 0.75 per agent, host and restoration cycle. Only A50 is present in the independent cohort. | 1, 2, 3 |
| O1 | ReCAP with all eligible reports, revisit interval 4 ticks and evidence lifetime 8 ticks. | 0 |
| PLUS | After the ReCAP decision, substitute a feasible Restore for Remove. | 0 |
| POST | Restrict that additional substitution to hosts with a previous successful restoration. Primary cohort only. | 0 |
| HISTORY, RAND, ALL | Starting from O0, substitute a feasible Restore for Remove after a prior restoration, with probability 876/1516, or at every opportunity, respectively. Independent cohort only. | 0 |

### Reading the episode columns

- `cohort`, `seed_id`, `arm` and `rep` identify a row. The `reset` digest checks the common initial state. `mode` distinguishes a new run (`native`), a previously recorded endpoint (`archive`) and an unchanged trajectory when no POST substitution was possible (`invariant`).
- `first` and `rmst2` are the first and second successful Impact times restricted at 499 ticks. Their seed means estimate restricted mean survival times. `first_event` and `second_event` distinguish a success on transition 499 from administrative censoring. `availability` is in percent. `down`, `ot_down`, `access_only` and `unknown` count unavailable, OT outage, access-only and unobserved ticks. There were no unknown ticks in episodes.csv. The single exception in direct_only.csv is documented above.
- `lwf`, `ria`, `asf` and `cost` are the positive loss components for local work, Red Impact, service access and Blue actions. Their sum is `total`. `reward` follows the public evaluation example, which excludes the last transition. `priv` and `priv_return` measure privileged critical-host occupancy and the portion after reacquisition, in host-ticks.
- `occupancy` and `analyse_ticks` count Restore and Analyse agent-ticks. `restore`, `block`, `allow`, `patrol` and `remove` count accepted starts. `inactive_at_start` counts restorations without an active Red session at dispatch. `due` and `on_time` count reopening obligations and timely completions.
- `epochs` and `admit` count restoration cycles and admitted cycles. `extra` counts evidence-based restorations in the admission experiment or substitutions for the three allocation controls. `upgrade` counts additional Plus or POST substitutions. `same_remove` records extra choices replacing Remove on the same host. Empty cells indicate counters unavailable for that record or outside that comparison.

### Paired estimates

Repetition means are computed **within each seed** before estimating population means. The indicators in Figure 4 are computed per episode before that averaging. For Table 7, a two-sided paired Student interval uses the sample standard deviation over seeds. Bonferroni families cover the six adjacent admission contrasts for mission outcomes and the three Plus contrasts separately. The ReCAP versus O0 contrast and costs use nominal 95% intervals. A separate 20,000-draw paired bootstrap uses seed 870038 for the independent endpoint check.

For Table 8, let *C* be a fixed control and *B* the reference that brings its mean cost toward ReCAP. Use ALL if *C* costs less, O0 if it costs more, and *C* alone at equal cost. The probability of using *C* for a whole episode is

```text
w = (mean_cost_ReCAP - mean_cost_B) / (mean_cost_C - mean_cost_B)
```

The estimate is the weighted mean of the two policies' observed outcomes. Costs can differ within a seed. In each of 20,000 paired bootstrap samples (seed 940088), resample complete environment rows and recalculate both the reference and the weight. Simultaneous 95% percentile intervals use tail probability 0.05/12 for six differences. Figure 5 applies the same point-estimate weights to the observed cumulative incidence curves. Their discrete survival integrals must agree with the reported restricted means.

### Secondary checks

| File | Unit and interpretation |
|---|---|
| [patrol.csv](data/patrol.csv) | One row per primary seed and patrol rule. Compare Uniform and ReCAP on mean longest OT-B inspection gaps. For Reset and ReCAP, divide completed reinspections by eligible restorations within each episode, then average the rates. The 10-tick window ends at the next restoration of the same host. |
| [revisit.csv](data/revisit.csv) and [sensitivity_seeds.csv](data/sensitivity_seeds.csv) | The 4- and 16-tick revisit rules on the primary seeds and a separate panel of 128 seeds. The latter are distinct from the 320 independent admission seeds. |
| [immediate.csv](data/immediate.csv) | At a revisit interval of 4 ticks, a lifetime of 0 admits a report on its reporting tick only. Of 192 primary episodes, 25 were replayed and 167 reused invariant trajectories. Only TEST141 changed actions. Run `python scripts/patrol_checks.py TEST141 --case D0` in the simulator environment with `PYTHONHASHSEED=0`. |
| [work_loss.csv](data/work_loss.csv) | Counts of local-work failures by applicable penalty (0, 1, 2 or 10) for each independent O0 and O1 episode. The counts include events with zero penalty. Multiply each count by its penalty to recover weighted loss. |
| [lifetime.csv](data/lifetime.csv) | Thirty-two selected primary episodes at a 16-tick revisit interval, each tested at evidence lifetimes 6 and 8. The agent first executed Restore and Remove on other hosts. `focal_restore` indicates restoration of the original host at the next opportunity. |
| [origins.csv](data/origins.csv) | Primary ReCAP decisions changed by a post-restoration report, with inspection type and report and dispatch times. |
| [first_difference.csv](data/first_difference.csv) | First differing action or target on the independent seeds where fixed History and ReCAP diverged. Active-session status refers to the ReCAP restoration target at dispatch. |
| [restorations.csv](data/restorations.csv) | Per-seed counts of additional restorations and targets with active and privileged Red sessions at dispatch, for O1 and the allocation controls. These are retrospective measurements. |

### Comparator provenance

[comparators.csv](data/comparators.csv) contains the measured returns, restricted times, availability percentages and weighted losses for the six external policies. The analysis reads the same 192 primary seeds as the ReCAP row. Each policy retained its original action interface and sampling behavior. Policy-visible information, particularly at reset, can differ. Table 9 is descriptive. The external agents' weights and source trees are distributed by their maintainers.

| Policies | Source revision and evaluation details |
|---|---|
| PUNCH v1, PUNCH v2 and File Info PPO | [CAGE 4 submissions, 9cc4ff8](https://github.com/PUNCH-Cyber/cage-4-submissions/tree/9cc4ff83d600b0c810dad2ec428e35c0f3a0b6b0). The two rule-based policies use their respective inspection and restoration logic. File Info PPO used the released Agent0 weights for all five agents with separate recurrent state. |
| KEEP | [Graph-based submission, 2afd652](https://github.com/cybermonic/cage-4-submission/tree/2afd652d80ce9d4051a07c23c2538f3dec6bb6c6). The original graph wrapper and stochastic evaluation used CPU PyTorch 2.2.0, PyTorch Geometric 2.3.1 and Ray 2.12.0. |
| H-MARL Meta and Expert | [Hierarchical MARL, 6fe960f](https://github.com/adityavs14/Hierarchical-MARL/tree/6fe960f5931f2d7dc5ef522f09ca4a179f377ee4). Separate configurations were evaluated with Ray 2.10.0 and CPU PyTorch 2.2.0. |

The published CSVs are a projection of the study's episode records. They omit machine-specific paths and simulator traces. The included simulator scripts cover the internal policy experiments. External policy comparisons can be recomputed from their recorded seed-level measurements. Running those policies from scratch also requires the external implementations, checkpoints, wrapper integration and separate compatible environments.
