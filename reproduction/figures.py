"""Publication figures from per-seed means and the cost-matched incidence curves."""

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np

INK = "#142f40"
SLATE = "#526470"
BLUE = "#145f8d"
TEAL = "#007665"
ORANGE = "#af501e"
COLORS = {"O1": BLUE, "HISTORY": TEAL, "RAND": ORANGE}
NAMES = {"O1": "ReCAP", "HISTORY": "History", "RAND": "Random"}
STYLE = {
    "font.family": "serif",
    "font.serif": ["Times New Roman", "STIXGeneral", "DejaVu Serif"],
    "font.size": 9,
    "font.weight": "normal",
    "mathtext.fontset": "stix",
    "text.color": INK,
    "axes.labelcolor": INK,
    "axes.edgecolor": INK,
    "axes.titleweight": "normal",
    "axes.labelweight": "normal",
    "axes.titlesize": 9.5,
    "axes.labelsize": 9.25,
    "axes.titlepad": 6,
    "axes.labelpad": 4,
    "axes.axisbelow": True,
    "axes.spines.right": False,
    "axes.spines.top": False,
    "axes.linewidth": 0.58,
    "xtick.color": INK,
    "ytick.color": INK,
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "xtick.major.size": 2.5,
    "ytick.major.size": 2.5,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "grid.linewidth": 0.44,
    "grid.color": "#d6e0e5",
    "legend.frameon": False,
    "pdf.fonttype": 42,
}


def admission(summary):
    fig, axes = plt.subplots(2, 2, figsize=(7.1, 3.72), dpi=160)
    fig.subplots_adjust(top=0.85, left=0.076, bottom=0.084, right=0.981, hspace=0.6, wspace=0.23)
    primary, independent = summary.loc["primary"], summary.loc["independent"]
    main_arms = ["O0", "A25", "A50", "A75", "O1", "PLUS"]
    paired_arms = ["O0", "A50", "O1", "PLUS"]
    ticks = np.array([0, 0.25, 0.5, 0.75, 1, 1.335])
    labels = ["α = 0", "0.25", "0.50", "0.75", "1 (ReCAP)", "Plus"]
    # Small offsets distinguish the two samples. Plus has no admission probability.
    panels = [
        ("rmst2", "(a) Second Impact RMST (ticks)", (438, 467), range(440, 466, 5)),
        ("availability", "(b) Mission availability (%)", (96.7, 99.32), np.arange(97, 99.1, 0.5)),
        ("lwf", "(c) Weighted local-work loss (points)", (0, 20), range(0, 21, 4)),
        ("cost", "(d) Defense cost (points)", (39.7, 49.6), range(40, 49, 2)),
    ]
    for ax, (field, title, limits, marks) in zip(axes.flat, panels):
        ax.set_title(title)
        ax.set_yticks(marks)
        ax.set_ylim(*limits)
        ax.set_xlim(-0.125, 1.445)
        ax.set_xticks(ticks, labels)
        ax.grid(axis="y")
        ax.axvline(1.18, color="#9babb6", lw=0.65, ls=(0, (2.7, 3.4)))
        values = primary.loc[main_arms, field].to_numpy()
        xs = ticks - 0.021
        ax.plot(xs[:-1], values[:-1], color=SLATE, lw=1.0)
        ax.plot(xs, values, ls="none", marker="o", ms=5.1, mfc="white", mec=SLATE, mew=1.0)
        ax.plot(
            ticks[[0, 2, 4, 5]] + 0.021,
            independent.loc[paired_arms, field],
            ls="none",
            marker="s",
            ms=5.5,
            mfc=BLUE,
            mec="white",
            mew=0.55,
            label="Independent (320 seeds)",
        )
    handles = [
        mpl.lines.Line2D([], [], marker="o", ms=5.1, mfc="white", mec=SLATE, lw=1, color=SLATE),
        axes[0, 0].lines[-1],
    ]
    fig.legend(
        handles,
        ["Primary (192 seeds)", "Independent (320 seeds)"],
        loc="upper center",
        bbox_to_anchor=(0.515, 1.01),
        ncol=2,
        handlelength=1.9,
        handletextpad=0.4,
    )
    return fig


def protection(summary):
    fig, axes = plt.subplots(1, 3, figsize=(7.1, 2.16), dpi=160)
    fig.subplots_adjust(left=0.113, right=0.986, top=0.71, bottom=0.165, wspace=0.2)
    order = ["O0", "A50", "O1", "PLUS"]
    labels = ["α = 0", "α = 0.50", "ReCAP", "Plus"]
    panels = [
        ("priv_return", "(a) Privilege after\nreacquisition (host-ticks)", 21.4, range(0, 21, 5)),
        ("large", "(b) Work loss ≥ 50 points\n(% of episodes)", 12.6, range(0, 13, 3)),
        ("joint", "(c) Full availability and\nno second Impact (%)", 69, range(0, 61, 15)),
    ]
    for i, (ax, (field, title, upper, ticks)) in enumerate(zip(axes, panels)):
        ax.set_title(title)
        ax.set(xlim=(0, upper), ylim=(3.5, -0.5))
        ax.set_xticks(ticks)
        ax.set_yticks(range(4), labels if i == 0 else [""] * 4)
        ax.tick_params(axis="y", length=0)
        ax.grid(axis="x")
        for j, (arm, color) in enumerate(zip(order, [SLATE, SLATE, BLUE, TEAL])):
            value = summary.loc[("independent", arm), field]
            if value:
                ax.barh(
                    j,
                    value,
                    height=0.49,
                    facecolor="white" if arm == "PLUS" else color,
                    edgecolor=color,
                    linewidth=0.8 if arm == "PLUS" else 0,
                )
            ax.annotate(
                f"{value:.2f}",
                (value, j),
                xytext=(3, 0),
                textcoords="offset points",
                va="center",
                color=color,
                fontsize=8.5,
            )
    return fig


def allocation(mixtures, curves):
    fig = plt.figure(figsize=(7.2, 3.60), dpi=160)
    ax = fig.add_axes([0.089, 0.155, 0.443, 0.746])
    ax.set_title("(a) Second Impact over time")
    ax.set(
        xlim=(0, 499),
        ylim=(0, 25),
        xlabel="Elapsed time (ticks)",
        ylabel="Cumulative incidence (%)",
    )
    ax.set_yticks(range(0, 26, 5))
    ax.set_xticks([0, 100, 167, 250, 334, 400, 499])
    ax.grid(axis="y")
    for x in (167, 334):
        ax.axvline(x, color="#9babb6", lw=0.61, ls=(0, (2, 2.8)), zorder=1)
    ax.add_patch(
        Rectangle(
            (0.018, 0.62), 0.535, 0.35, fc="white", ec="none", transform=ax.transAxes, zorder=3
        )
    )

    def key(x, y, text, color=INK, ha="left"):
        ax.text(
            x,
            y,
            text,
            ha=ha,
            va="center",
            transform=ax.transAxes,
            color=color,
            zorder=4,
            fontsize=8.5,
        )

    key(0.052, 0.917, "Policy")
    key(0.523, 0.917, "RMST$_2$ (ticks)", ha="right")
    for j, (arm, marker, style) in enumerate(
        [("O1", "o", "-"), ("HISTORY", "D", (0, (4, 1.6))), ("RAND", "s", (0, (1.5, 1.45)))]
    ):
        color = COLORS[arm]
        y = curves[arm]
        ax.step(curves.index, y, where="post", color=color, lw=1.4, ls=style, zorder=2 - j * 0.1)
        ax.plot(
            499,
            y.iloc[-1],
            marker=marker,
            color=color,
            mec="white",
            mew=0.44,
            ms=4.6,
            clip_on=False,
        )
        ax.annotate(
            f"{y.iloc[-1]:.2f}%",
            (499, y.iloc[-1]),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            color=color,
            fontsize=8.9,
            annotation_clip=False,
        )
        h = 0.84 - 0.077 * j
        ax.plot([0.05, 0.14], [h, h], ls=style, lw=1.25, transform=ax.transAxes, c=color, zorder=4)
        ax.plot(
            [0.095], [h], marker=marker, ms=3.2, mew=0, c=color, transform=ax.transAxes, zorder=4
        )
        key(0.16, h, NAMES[arm], color)
        key(0.523, h, f"{mixtures.loc[arm, 'rmst2']:.2f}", color, "right")
    for bottom, field, title in [
        (0.608, "down", "(b) Mission downtime (ticks)"),
        (0.155, "lwf", "(c) Weighted work loss (points)"),
    ]:
        bars = fig.add_axes([0.695, bottom, 0.278, 0.293])
        bars.set_title(title)
        bars.set(xlim=(0, 17.2), ylim=(2.5, -0.5))
        bars.set_yticks(range(3), list(NAMES.values()))
        bars.tick_params(axis="y", length=0, pad=4.2)
        bars.set_xticks([0, 4, 8, 12, 16])
        bars.grid(axis="x")
        for j, arm in enumerate(NAMES):
            color = COLORS[arm]
            value = mixtures.loc[arm, field]
            bars.get_yticklabels()[j].set_color(color)
            bars.barh(j, value, height=0.55, color=color, zorder=2)
            bars.annotate(
                f"{value:.2f}",
                (value, j),
                xytext=(3, 0),
                textcoords="offset points",
                va="center",
                color=color,
                fontsize=8.6,
            )
    return fig


def render(out, summary, mixtures, curves):
    with mpl.rc_context(STYLE):
        for number, fig in enumerate(
            [admission(summary), protection(summary), allocation(mixtures, curves)], 2
        ):
            fig.savefig(out / f"figure{number}.png", dpi=600)
            fig.savefig(
                out / f"figure{number}.pdf", metadata={"CreationDate": None, "ModDate": None}
            )
            plt.close(fig)
