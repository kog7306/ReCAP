"""Recreate Tables 7–9 and Figures 2–5 from the distributed episode records."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import t

DATA = Path(__file__).resolve().parent / "data"
OUTCOMES = ["rmst2", "availability", "lwf"]
METRICS = [*OUTCOMES, "cost"]
HORIZON = 499
DRAWS = 20_000
ADMISSION = ["O0", "A25", "A50", "A75", "O1", "PLUS"]
CONFIRMATION = ["O0", "A50", "O1", "PLUS"]
ALLOCATION = ["O1", "O0", "RAND", "HISTORY", "ALL"]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_inputs():
    for line in (DATA / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, name = line.split()
        require(
            hashlib.sha256((DATA / name).read_bytes()).hexdigest() == digest,
            f"Input checksum mismatch for {name}. Use a clean checkout.",
        )
    runs = pd.read_csv(DATA / "episodes.csv", float_precision="round_trip")
    seeds = pd.read_csv(DATA / "seeds.csv")
    require(
        seeds.env_seed.nunique() == seeds.seed_id.nunique() == len(seeds) == 512,
        "Expected independent environment seeds.",
    )
    require(not runs.duplicated(["seed_id", "arm", "rep"]).any(), "Duplicate episode.")
    require(runs.groupby("seed_id").reset.nunique().eq(1).all(), "Unpaired initial states.")
    require(runs.due.eq(runs.on_time).all(), "Unexpected reopening count.")
    require(runs.total.eq(runs.cost + runs.lwf + runs.ria + runs.asf).all(), "Incorrect loss.")
    require(runs.occupancy.eq(5 * runs.cost).all(), "Unexpected restoration duration.")
    require(
        np.allclose(runs.availability, 100 * (1 - runs.down / HORIZON)), "Invalid availability."
    )
    require(runs.down.eq(runs.ot_down + runs.access_only).all(), "Invalid downtime.")
    require(
        runs.second_event.le(runs.first_event).all() and runs.rmst2.ge(runs["first"]).all(),
        "Event ordering error.",
    )
    require(runs.loc[runs.second_event.eq(0), "rmst2"].eq(HORIZON).all(), "Censoring error.")
    require(len(runs) == 5376, "Unexpected number of records.")
    for cohort, arms, n in [
        ("primary", [*ADMISSION, "POST"], 192),
        ("independent", [*CONFIRMATION, "RAND", "HISTORY", "ALL"], 320),
    ]:
        ids = set(seeds.loc[seeds.cohort.eq(cohort), "seed_id"])
        require(len(ids) == n, f"Invalid {cohort} roster.")
        for arm in arms:
            subset = runs.loc[runs.cohort.eq(cohort) & runs.arm.eq(arm)]
            reps = [1, 2, 3] if arm in {"A25", "A50", "A75"} else [0]
            for rep in reps:
                require(
                    set(subset.loc[subset.rep.eq(rep), "seed_id"]) == ids,
                    f"Incomplete panel for {cohort}, {arm}, replicate {rep}.",
                )
    return runs


def summarize(runs):
    # Thresholds apply separately to each realization before averaging within seed.
    derived = runs.assign(
        large=100 * runs.lwf.ge(50),
        joint=100 * (runs.down.eq(0) & runs.second_event.eq(0)),
        second_pct=100 * runs.second_event,
    )
    names = [
        *METRICS,
        "reward",
        "first",
        "first_event",
        "second_pct",
        "down",
        "large",
        "joint",
        "priv",
        "priv_return",
        "total",
        "occupancy",
        "inactive_at_start",
        "due",
        "on_time",
        "analyse_ticks",
        "patrol",
        "remove",
    ]
    paired = derived.groupby(["cohort", "arm", "seed_id"])[names].mean()
    summary = paired.groupby(level=["cohort", "arm"]).mean()
    return paired.loc["primary"], paired.loc["independent"], summary


def paired_interval(delta, family=1, alpha=0.05):
    n = len(delta)
    center = np.mean(delta)
    half = t.ppf(1 - alpha / (2 * family), n - 1) * np.std(delta, ddof=1) / np.sqrt(n)
    return dict(estimate=center, lower=center - half, upper=center + half)


def integrated(runs):
    """Compare Direct only and ReCAP on the same primary seeds (Table 7, Figure 2)."""
    recap = (
        runs.loc[runs.cohort.eq("primary") & runs.arm.eq("O1")].set_index("seed_id").sort_index()
    )
    direct = (
        pd.read_csv(DATA / "direct_only.csv", float_precision="round_trip")
        .set_index("seed_id")
        .sort_index()
    )
    require(
        direct.index.equals(recap.index) and direct.reset.equals(recap.reset),
        "Unpaired Direct only records.",
    )
    paths = pd.read_csv(DATA / "availability_paths.csv", dtype=str)
    require(
        len(paths) == 2 * len(recap) and set(paths.arm) == {"DIRECT", "O1"}, "Invalid path roster."
    )
    ticks = np.arange(1, HORIZON + 1)
    series = {"tick": ticks}
    for arm, name, frame in [("DIRECT", "direct", direct), ("O1", "recap", recap)]:
        traces = paths.loc[paths.arm.eq(arm)].set_index("seed_id").sort_index()
        require(traces.index.equals(recap.index), "Mismatched path identifiers.")
        require(traces.path.str.fullmatch(r"[01?]{499}").all(), "Invalid availability path.")
        status = np.array([list(path) for path in traces.path])
        up = status == "1"
        require(
            np.array_equal((status == "?").sum(axis=1), frame.unknown), "Unknown count mismatch."
        )
        require(
            np.allclose(up.mean(axis=1) * 100, frame.availability, atol=1e-8, rtol=0),
            "Uptime mismatch.",
        )
        if arm == "DIRECT":
            require(np.array_equal(up.sum(axis=1), direct.uptime), "Direct uptime mismatch.")
        # A success at tick 499 and censoring give the same RMST but different event counts.
        require(
            frame.second_event.isin([0, 1]).all() and frame.rmst2.between(1, HORIZON).all(),
            "Invalid second Impact status or time.",
        )
        when = np.where(frame.second_event == 1, frame.rmst2, HORIZON + 1)
        free = when[:, None] > ticks
        require(np.array_equal(np.minimum(when, HORIZON), frame.rmst2), "Invalid censoring.")
        series[name + "_event_free_n"] = free.sum(axis=0)
        series[name + "_available_n"] = up.sum(axis=0)
        # A confirmed earlier outage fixes the joint outcome even if a later tick is missing.
        series[name + "_joint_n"] = (np.logical_and.accumulate(up, axis=1) & free).sum(axis=0)
        series[name + "_joint_upper_n"] = (
            np.logical_and.accumulate(status != "0", axis=1) & free
        ).sum(axis=0)

    profile = pd.DataFrame(series)
    rq2 = profile.loc[profile.tick.isin([167, 334, HORIZON]), ["tick"]].copy()
    rq2["n"] = len(recap)
    for name in ["direct", "recap"]:
        for suffix in ["_joint_n", "_joint_upper_n"]:
            rq2[name + suffix] = profile[name + suffix]
        rq2[name + "_joint_pct"] = 100 * rq2[name + "_joint_n"] / len(recap)
    rq2["difference_n"] = rq2.recap_joint_n - rq2.direct_joint_n
    rq2["difference_pp"] = 100 * rq2.difference_n / len(recap)
    return direct, profile, rq2.reset_index(drop=True)


def integrated_contrast(primary, direct):
    """Paired estimates with simultaneous coverage for delay and availability only."""
    rows = []
    for metric in METRICS:
        family = 2 if metric in ("rmst2", "availability") else 1
        delta = (primary.loc["O1", metric] - direct[metric]).to_numpy()
        ci90 = paired_interval(delta, alpha=0.10)
        rows.append(
            dict(
                arm="O1",
                reference="DIRECT",
                metric=metric,
                n=len(delta),
                family=family,
                **paired_interval(delta, family),
                lower90=ci90["lower"],
                upper90=ci90["upper"],
            )
        )
    return pd.DataFrame(rows)


def availability_sensitivity(primary, direct):
    """Report both limits for ReCAP minus Direct only, with paired intervals."""
    rows = []
    for assumption, count in [
        ("unavailable", direct.uptime),
        ("available", direct.uptime + direct.unknown),
    ]:
        delta = primary.loc["O1", "availability"] - 100 * count / HORIZON
        rows.append(dict(missing_as=assumption, **paired_interval(delta.to_numpy(), family=2)))
    return pd.DataFrame(rows)


def table7(panel):
    contrasts = [("A50", "O0", 6), ("O1", "A50", 6), ("O1", "O0", 1), ("PLUS", "O1", 3)]
    results = []
    for a, b, size in contrasts:
        delta = panel.loc[a] - panel.loc[b]
        for k in METRICS:
            family = size if k != "cost" else 1
            diff = delta[k].to_numpy()
            ci90 = paired_interval(diff, alpha=0.10)
            results.append(
                dict(
                    arm=a,
                    reference=b,
                    metric=k,
                    n=len(diff),
                    family=family,
                    **paired_interval(diff, family),
                    lower90=ci90["lower"],
                    upper90=ci90["upper"],
                )
            )
    return pd.DataFrame(results)


def endpoint_bootstrap(panel):
    # The same seed indices apply to all three outcomes, including censored pairs.
    delta = (panel.loc["O1"] - panel.loc["O0"])[OUTCOMES].to_numpy()
    rng = np.random.default_rng(870038)
    n = len(delta)
    indices = rng.integers(n, size=(DRAWS, n), dtype=np.int32)
    output = []
    for k, diff in zip(OUTCOMES, delta.T):
        means = diff[indices].mean(axis=1)
        lo, hi = np.quantile(means, [0.025, 0.975])
        output.append(dict(metric=k, estimate=diff.mean(), lower=lo, upper=hi))
    return pd.DataFrame(output)


def mix(means, control):
    """Interpolate at the mean ReCAP cost in each original or resampled panel."""
    target = means[:, 0, 0]
    candidate = means[:, ALLOCATION.index(control), :]
    cost = candidate[:, 0]
    anchor_index = np.where(cost > target, ALLOCATION.index("O0"), ALLOCATION.index("ALL"))
    anchor = means[np.arange(len(means)), anchor_index]
    gap = cost - anchor[:, 0]
    weight = np.divide(target - anchor[:, 0], gap, out=np.full_like(target, np.nan), where=gap != 0)
    weight[target == cost] = 1
    require(((weight >= 0) & (weight <= 1)).all(), "Cost match outside observed range.")
    result = weight[:, None] * candidate + (1 - weight[:, None]) * anchor
    require(np.allclose(result[:, 0], target), "Mixture cost mismatch.")
    return weight, anchor_index, result


def table8(panel):
    # Axis order: matched seed, policy, metric. Redraw whole seed rows.
    fields = ["cost", *OUTCOMES, "down", "second_pct"]
    data = np.stack([panel.loc[a, fields].to_numpy() for a in ALLOCATION], axis=1)
    means = data.mean(axis=0, keepdims=True)
    n = len(data)
    rng = np.random.default_rng(940088)
    sampled = np.empty((DRAWS, len(ALLOCATION), 4))
    for start in range(0, DRAWS, 250):
        ids = rng.integers(0, n, size=(250, n))
        sampled[start : start + 250] = data[ids, :, :4].mean(axis=1)
    tail = 0.05 / (2 * 6)
    estimates, costs, observed = [], [], []

    def record(arm, weight, anchor, values):
        return dict(arm=arm, weight=weight, anchor=anchor, **dict(zip(fields, values)))

    mixed = [record("O1", 1, "O1", means[0, 0])]
    for arm in ("HISTORY", "RAND"):
        # The fixed-control comparisons and cost equivalence use paired t intervals.
        raw = data[:, 0] - data[:, ALLOCATION.index(arm)]
        ci = paired_interval(raw[:, 0], alpha=0.10)
        costs.append(dict(control=arm, **ci, equivalent=ci["lower"] > -1 and ci["upper"] < 1))
        weight, anchor, estimate = mix(means, arm)
        mixed.append(record(arm, weight[0], ALLOCATION[anchor[0]], estimate[0]))
        _, _, resampled = mix(sampled, arm)
        diff = sampled[:, 0, 1:] - resampled[:, 1:]
        low, high = np.quantile(diff, [tail, 1 - tail], axis=0)
        for j, k in enumerate(OUTCOMES):
            observed.append(dict(control=arm, metric=k, **paired_interval(raw[:, j + 1], 6)))
            estimates.append(
                dict(
                    control=arm,
                    share_pct=100 * weight[0],
                    metric=k,
                    estimate=means[0, 0, j + 1] - estimate[0, j + 1],
                    lower=low[j],
                    upper=high[j],
                )
            )
    return (
        pd.DataFrame(estimates),
        pd.DataFrame(mixed).set_index("arm"),
        pd.DataFrame(costs),
        pd.DataFrame(observed),
    )


def incidence_curves(runs, mixtures):
    curves = {}
    for arm in ALLOCATION:
        records = runs.loc[runs.arm.eq(arm) & runs.second_event.eq(1)]
        counts = np.bincount(records.rmst2, minlength=HORIZON + 1)
        curves[arm] = counts.cumsum() * 100 / runs.seed_id.nunique()
    result = pd.DataFrame(index=pd.RangeIndex(HORIZON + 1, name="tick"))
    for arm, row in mixtures.iterrows():
        curve = row.weight * curves[arm] + (1 - row.weight) * curves[row.anchor]
        require(np.isclose(curve[-1], row.second_pct), "Incidence endpoint mismatch.")
        require(np.isclose(sum(1 - curve[:-1] / 100), row.rmst2), "RMST and curve disagree.")
        result[arm] = curve
    return result


def table9(primary):
    external = pd.read_csv(DATA / "comparators.csv")
    ids = set(primary.loc["O1"].index)
    require(
        len(external) == len(ids) * 6
        and external.policy.nunique() == 6
        and all(set(g.seed_id) == ids for _, g in external.groupby("policy")),
        "Comparator seeds.",
    )
    fields = ["reward", *OUTCOMES]
    result = external.groupby("policy")[fields].mean()
    result.loc["ReCAP"] = primary.loc["O1", fields].mean()
    return result.sort_values("reward", ascending=False)


def frontier(values, include_cost=False):
    """Nondominance among the measured settings of one panel."""
    objectives = values[METRICS if include_cost else OUTCOMES].copy()
    objectives["lwf"] *= -1
    if include_cost:
        objectives["cost"] *= -1
    result = []
    for name, point in objectives.iterrows():
        delta = objectives - point
        dominates = delta.ge(-1e-10).all(axis=1) & delta.gt(1e-10).any(axis=1)
        if not dominates.any():
            result.append(name)
    return result


def auxiliary(runs, independent, summary):
    patrol = pd.read_csv(DATA / "patrol.csv")
    patrol["rate"] = 100 * patrol.reinspected / patrol.eligible
    gap = patrol.pivot(index="seed_id", columns="rule", values="otb_gap")
    onset = pd.read_csv(DATA / "origins.csv")
    decisions = pd.read_csv(DATA / "first_difference.csv")
    split = decisions.loc[decisions.recap.eq("Restore") & decisions.history.eq("Analyse")]
    context = pd.read_csv(DATA / "restorations.csv")
    life = pd.read_csv(DATA / "lifetime.csv")
    immediate = pd.read_csv(DATA / "immediate.csv").set_index("seed_id")
    reference = runs[runs.cohort.eq("primary") & runs.arm.eq("O1")].set_index("seed_id")
    require(set(immediate.index) == set(reference.index) and len(immediate) == 192, "Unpaired D0.")
    reference = reference.loc[immediate.index]
    metrics = ["rmst2", "availability", "lwf"]
    require(np.allclose(immediate[metrics], reference[metrics]), "D0 outcome mismatch.")
    costs = pd.read_csv(DATA / "work_loss.csv").set_index(["seed", "arm"])
    observed = runs[runs.cohort.eq("independent") & runs.arm.isin(["O0", "O1"])].set_index(
        ["seed_id", "arm"]
    )
    require(
        costs.index.is_unique and set(costs.index) == set(observed.index), "Unpaired work loss."
    )
    counts_by_weight = costs[["zero", "one", "two", "ten"]]
    require(counts_by_weight.sum(axis=1).eq(costs.failure_count).all(), "Failure count mismatch.")
    require((counts_by_weight @ [0, 1, 2, 10]).eq(costs.weighted_loss).all(), "Invalid weight.")
    require(
        np.array_equal(costs.weighted_loss, observed.loc[costs.index, "lwf"]), "Work loss mismatch."
    )
    timing = pd.read_csv(DATA / "revisit.csv")
    checks = {}
    for name, frame in timing.groupby("cohort"):
        ids = frame.pivot(index="seed_id", columns="kappa", values="rmst2")
        require(not ids.isna().any().any(), "Unpaired timing data.")
        patrols = frame.groupby("kappa").patrol.mean()
        ci = paired_interval((ids[16] - ids[4]).to_numpy(), alpha=0.10)
        checks[name] = dict(
            n=len(ids),
            rmst2_difference=ci["estimate"],
            lower_one_sided_95=ci["lower"],
            patrol_change_pct=100 * (patrols[16] / patrols[4] - 1),
        )

    profiles = {}
    for label, options in [("primary", ADMISSION), ("independent", CONFIRMATION)]:
        means = summary.loc[label].loc[options]
        profiles[label] = dict(
            admission=frontier(means.drop("PLUS")),
            plus=frontier(means),
            including_cost=frontier(means, True),
        )
        crew = runs[runs.cohort.eq(label) & runs.arm.eq("O1")]
        profiles[label]["reopening"] = dict(
            episodes=int(crew.due.gt(0).sum()),
            due=int(crew.due.sum()),
            on_time=int(crew.on_time.sum()),
        )
    profile = summary.loc["primary", :].loc[ADMISSION[1:4], METRICS]
    contrasts = profile - summary.loc[("primary", "O1"), METRICS]
    eligible = contrasts.loc[
        (contrasts.rmst2 > -10)
        & (contrasts.availability > -1)
        & (contrasts.lwf < 1)
        & (contrasts.cost <= -1)
    ]
    require(eligible.empty, "The archived fallback no longer matches the primary selection rule.")

    diff = independent.loc["O1"] - independent.loc["O0"]
    longer = diff.rmst2.gt(0)
    mid = runs[runs.arm.isin(["A25", "A50", "A75"]) & runs.cohort.eq("primary")]
    counts = mid.groupby("arm")[["admit", "epochs"]].sum()
    controls = runs[runs.cohort.eq("primary") & runs.arm.eq("POST")]
    core = runs[runs.cohort.eq("independent") & runs.arm.eq("O1")]
    return dict(
        immediate_only_action_changes=immediate.index[
            immediate.action.ne(reference.action)
        ].tolist(),
        work_failures_by_penalty=costs.groupby(level="arm").sum().to_dict("index"),
        nondominance_and_reopening=profiles,
        qualifying_intermediate_settings=eligible.index.tolist(),
        fallback="A50",
        admission_rates_pct=(100 * counts.admit / counts.epochs).to_dict(),
        first_events={a: int(independent.loc[a].first_event.sum()) for a in ("O0", "O1")},
        second_events={a: int(independent.loc[a].second_pct.sum() / 100) for a in ("O0", "O1")},
        longer_delay_pairs=int(longer.sum()),
        longer_with_no_worse_availability_or_loss=int(
            (longer & diff.availability.ge(0) & diff.lwf.le(0)).sum()
        ),
        total_loss_change=dict(
            mean=diff.total.mean(),
            lower=int(diff.total.lt(0).sum()),
            same=int(diff.total.eq(0).sum()),
            higher=int(diff.total.gt(0).sum()),
        ),
        restricted_plus_substitutions=int(controls.upgrade.sum()),
        change_by_evidence=dict(all=int(core.extra.sum()), same_remove=int(core.same_remove.sum())),
        patrol_gap_mean=gap.mean().to_dict(),
        otb_inspections=patrol.groupby("rule").otb_inspections.mean().to_dict(),
        shorter_gap_pairs=int(gap.ReCAP.lt(gap.Uniform).sum()),
        reinspection_pct=patrol.groupby("rule").rate.mean().dropna().to_dict(),
        revisit_kappa16_minus_kappa4=checks,
        controlled_revisit=life.groupby("delta")
        .focal_restore.agg(["sum", "size"])
        .to_dict("index"),
        evidence_origin=onset.origin.value_counts().to_dict(),
        evidence_age_ticks=(onset.tick - onset.report_tick).value_counts().to_dict(),
        restoration_context=context.groupby("arm")[["added", "active", "root"]]
        .sum()
        .to_dict("index"),
        history_first_difference=dict(
            episodes=int(decisions.seed_id.nunique()),
            restore_vs_analyse=len(split),
            same_host=int(split.same_host.sum()),
            active_session=int(split.active_on_recap_target.sum()),
        ),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("runs/reproduction"),
        help="directory for generated tables and figures",
    )
    parser.add_argument("--tables-only", action="store_true", help="skip figure rendering")
    args = parser.parse_args()
    out = args.output.resolve()
    require(out != DATA and DATA not in out.parents, "Choose an output directory outside data/.")
    runs = validate_inputs()
    primary, independent, summary = summarize(runs)
    direct, profile, rq2 = integrated(runs)
    comparison = integrated_contrast(primary, direct)
    deltas, mixtures, costs, fixed = table8(independent)
    curves = incidence_curves(runs.loc[runs.cohort.eq("independent")], mixtures)
    checks = auxiliary(runs, independent, summary)
    outputs = {
        "table7": pd.concat([comparison, table7(independent)], ignore_index=True),
        "figure2": profile[
            [
                "tick",
                "direct_event_free_n",
                "direct_available_n",
                "recap_event_free_n",
                "recap_available_n",
            ]
        ],
        "continuity": profile,
        "availability_sensitivity": availability_sensitivity(primary, direct),
        "rq2": rq2,
        "table8": deltas,
        "table9": table9(primary).reset_index(),
        "means": summary.reset_index(),
        "mixtures": mixtures.reset_index(),
        "incidence": curves.reset_index(),
        "cost_equivalence": costs,
        "fixed_controls": fixed,
        "endpoint_bootstrap": endpoint_bootstrap(independent),
    }
    out.mkdir(parents=True, exist_ok=True)
    for name, table in outputs.items():
        table.to_csv(out / f"{name}.csv", index=False, float_format="%.12g")
    (out / "checks.json").write_text(
        json.dumps(checks, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    if not args.tables_only:
        from figures import render

        render(out, profile, summary, mixtures, curves)
    print(
        f"Verified {len(runs):,} records and {len(direct)} Direct only episodes on 192 primary and 320 independent seeds."
    )
    print(f"Saved results to {out}")


if __name__ == "__main__":
    main()
