"""Figures 2–5 from the measured time series, seed means and cost-matched mixtures."""

from pathlib import Path

import matplotlib as mpl
import numpy as np

mpl.use("Agg")
from matplotlib import pyplot as plt, font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.ticker import FormatStrFormatter


def save(out, fig, number, **settings):
    stem = out / f"figure{number}"
    fig.savefig(stem.with_suffix(".png"), dpi=600, **settings)
    metadata = {"CreationDate": None}
    if number in (3, 4):
        metadata["Creator"] = "Matplotlib"
    fig.savefig(
        stem.with_suffix(".pdf"),
        dpi=300 if number != 5 else 160,
        metadata=metadata,
        **settings,
    )
    plt.close(fig)


def profiles(out, series):
    """Figure 2. Counts use the common denominator of 192 matched episodes."""
    t = series["tick"].to_numpy()
    assert np.array_equal(t, np.arange(1, 500))
    ink = "#172c3b"
    base = "#405664"
    grey = "#536b7b"
    blue = "#0867a5"
    light = "#d6dfe5"
    mpl.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "STIXGeneral"],
            "font.size": 11.6,
            "font.weight": "normal",
            "text.color": ink,
            "axes.titleweight": "normal",
            "axes.titlesize": 12.5,
            "axes.labelcolor": ink,
            "axes.labelsize": 11.4,
            "axes.labelweight": "normal",
            "xtick.color": ink,
            "ytick.color": ink,
            "xtick.labelsize": 10.5,
            "ytick.labelsize": 10.5,
            "axes.edgecolor": grey,
            "axes.linewidth": 0.75,
            "axes.spines.right": False,
            "axes.spines.top": False,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "mathtext.fontset": "stix",
            "axes.unicode_minus": True,
        }
    )

    def tag(a, x, y, txt, color, dx, dy, h="left", size=10.8):
        a.annotate(
            txt,
            (x, y),
            xytext=(dx, dy),
            ha=h,
            va="center",
            textcoords="offset points",
            fontsize=size,
            color=color,
            bbox=dict(fc="white", ec="none", pad=0.15, alpha=0.92),
        )

    def clock(a, limits, yticks, phase_y=0.095):
        a.set_xlim(0, 499)
        a.set_ylim(*limits)
        a.set_xticks([0, 100, 167, 250, 334, 400, 499])
        a.set_yticks(yticks)
        a.set_axisbelow(True)
        a.grid(axis="y", lw=0.55, c=light)
        for q in [167, 334]:
            a.axvline(q, c="#8899a6", lw=0.83, ls=(0, (3, 3)), zorder=0.8)
        for j, x in enumerate([83.5, 250.5, 416.5]):
            a.text(
                x,
                phase_y,
                "Phase " + str(j),
                transform=a.get_xaxis_transform(),
                color=grey,
                fontsize=10,
                ha="center",
                va="center",
                bbox=dict(boxstyle="square,pad=.04", fc="white", ec="none", alpha=0.88),
            )
        a.set_xlabel("Elapsed time (ticks)", labelpad=5)
        a.tick_params(length=3, pad=4)

    def layout():
        fig, axs = plt.subplots(1, 2, figsize=(10.4, 3.59))
        fig.subplots_adjust(left=0.066, right=0.981, bottom=0.188, top=0.791, wspace=0.244)
        return fig, axs

    def legend(fig, handles, names):
        fig.legend(
            handles=handles,
            labels=names,
            frameon=False,
            loc="upper center",
            bbox_to_anchor=(0.524, 1.02),
            ncol=len(names),
            columnspacing=2.4,
            handlelength=2.8,
            handletextpad=0.68,
            fontsize=11.7,
        )

    def profile():
        fig, axes = layout()
        fig.subplots_adjust(left=0.06, right=0.936, wspace=0.42)
        for a, col, ttl, yl, yt in zip(
            axes,
            ["event_free", "available"],
            ["(a) No second Impact", "(b) Mission availability at each tick"],
            [(54, 102), (67, 102)],
            [[60, 70, 80, 90, 100], [70, 75, 80, 85, 90, 95, 100]],
        ):
            a.set_title(ttl, pad=7)
            a.set_ylabel("Episodes (%)", labelpad=5)
            clock(a, yl, yt, 0.065 if col == "event_free" else 0.062)
            lines = []
            for k, c, ls in [("direct", base, (0, (4, 2.25))), ("recap", blue, "-")]:
                y = series[f"{k}_{col}_n"].to_numpy() * 100.0 / 192
                if col == "event_free":
                    assert np.all(np.diff(y) <= 0)
                x = t if col == "available" else np.r_[0, t]
                y = y if col == "available" else np.r_[100, y]
                (h,) = a.step(
                    x,
                    y,
                    where="post",
                    c=c,
                    ls=ls,
                    lw=1.5 if col == "event_free" else 1.22,
                )
                lines.append(h)
                a.plot(
                    499,
                    y[-1],
                    marker="o" if k == "recap" else "s",
                    color=c,
                    ms=4.5,
                    clip_on=False,
                )
                dy = 0
                tag(a, 499, y[-1], f"{y[-1]:.2f}%", c, 5, dy, "left", 10)
        legend(fig, lines, ["Direct only", "ReCAP"])
        save(out, fig, 2, facecolor="white", bbox_inches="tight", pad_inches=0.11)

    profile()


def admission(out, summary):
    """Figures 3 and 4. Each row is a mean across equally weighted seeds."""
    main = ["O0", "A25", "A50", "A75", "O1"]
    new = ["O0", "A50", "O1"]

    def val(co, a, m):
        cohort = {"MAIN": "primary", "NEW": "independent"}[co]
        return float(summary.loc[(cohort, a), m])

    ink, blue, teal, slate, grid = "#162f40", "#115e92", "#096959", "#53646f", "#d6dfe5"
    mpl.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "STIXGeneral", "DejaVu Serif"],
            "font.weight": "normal",
            "axes.titleweight": "normal",
            "axes.labelweight": "normal",
            "mathtext.fontset": "stix",
            "font.size": 9,
            "axes.titlesize": 9.6,
            "axes.labelsize": 9,
            "axes.labelpad": 4.2,
            "axes.axisbelow": True,
            "axes.titlepad": 7,
            "axes.spines.right": False,
            "axes.spines.top": False,
            "axes.linewidth": 0.65,
            "grid.linewidth": 0.43,
            "grid.color": grid,
            "text.color": ink,
            "axes.labelcolor": ink,
            "axes.edgecolor": ink,
            "xtick.color": ink,
            "ytick.color": ink,
            "xtick.major.size": 2.6,
            "ytick.major.size": 2.6,
            "xtick.major.width": 0.55,
            "ytick.major.width": 0.55,
            "xtick.labelsize": 8.6,
            "ytick.labelsize": 8.6,
            "legend.frameon": False,
            "legend.fontsize": 8.9,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )

    def matrix():
        f, axes = plt.subplots(2, 2, figsize=(7.1, 3.72))
        f.subplots_adjust(
            left=0.076, right=0.981, top=0.849, bottom=0.085, hspace=0.60, wspace=0.235
        )
        for ax, (m, title, ylim, ticks) in zip(
            axes.flat,
            [
                (
                    "rmst2",
                    "(a) Second Impact RMST (ticks)",
                    (438, 467),
                    [440, 445, 450, 455, 460, 465],
                ),
                (
                    "availability",
                    "(b) Mission availability (%)",
                    (96.7, 99.32),
                    [97, 97.5, 98, 98.5, 99],
                ),
                (
                    "lwf",
                    "(c) Weighted local-work loss (points)",
                    (0, 20),
                    [0, 4, 8, 12, 16, 20],
                ),
                (
                    "cost",
                    "(d) Defense cost (points)",
                    (39.7, 49.55),
                    [40, 42, 44, 46, 48],
                ),
            ],
        ):
            ax.set_title(title, fontsize=9.55, pad=5.7)
            ax.grid(axis="y")
            ax.set_ylim(ylim)
            ax.set_yticks(ticks)
            ax.set_xticks(
                [0, 1, 2, 3, 4, 5.34],
                ["α = 0", "0.25", "0.50", "0.75", "1 (ReCAP)", "Plus"],
            )
            ax.set_xlim(-0.5, 5.77)
            ax.axvline(4.72, color="#9DAFBA", lw=0.69, ls=(0, (3, 3)))
            if m == "availability":
                ax.yaxis.set_major_formatter(FormatStrFormatter("%.1f"))
            for co, aa, offset in [("MAIN", main, -0.085), ("NEW", new, 0.085)]:

                def xx(a):
                    return (main.index(a) if a != "PLUS" else 5.34) + offset

                if co == "MAIN":
                    ax.plot(
                        [xx(a) for a in aa],
                        [val(co, a, m) for a in aa],
                        color=slate,
                        lw=1.05,
                    )
                for a in aa + ["PLUS"]:
                    ax.plot(
                        xx(a),
                        val(co, a, m),
                        marker="o" if co == "MAIN" else "s",
                        mec=slate if co == "MAIN" else "white",
                        mfc="white" if co == "MAIN" else blue,
                        ms=5.1 if co == "MAIN" else 5.5,
                        mew=1 if co == "MAIN" else 0.6,
                        ls="none",
                    )
        handles = [
            Line2D(
                [],
                [],
                marker="o",
                ms=5,
                mfc="white",
                mew=1,
                color=slate,
                lw=1.05,
                label="Primary (192 seeds)",
            ),
            Line2D(
                [],
                [],
                marker="s",
                ms=5.5,
                mec="white",
                mew=0.6,
                color=blue,
                ls="none",
                label="Independent (320 seeds)",
            ),
        ]
        f.legend(
            handles=handles,
            loc="upper center",
            ncol=2,
            handlelength=1.9,
            columnspacing=2.1,
            handletextpad=0.5,
            bbox_to_anchor=(0.52, 1.004),
        )

        save(out, f, 3)

    def companion():
        f, axes = plt.subplots(1, 3, figsize=(7.1, 2.16))
        f.subplots_adjust(left=0.113, right=0.986, bottom=0.165, top=0.711, wspace=0.20)
        for i, (ax, (m, title, ticks, right)) in enumerate(
            zip(
                axes,
                [
                    (
                        "priv_return",
                        "(a) Privilege after\nreacquisition (host-ticks)",
                        [0, 5, 10, 15, 20],
                        21.4,
                    ),
                    (
                        "large",
                        "(b) Work loss ≥ 50 points\n(% of episodes)",
                        [0, 3, 6, 9, 12],
                        12.6,
                    ),
                    (
                        "joint",
                        "(c) Full availability and\nno second Impact (%)",
                        [0, 15, 30, 45, 60],
                        68.8,
                    ),
                ],
            )
        ):
            ax.set_title(title, fontsize=9.45)
            ax.set_yticks(
                [3, 2, 1, 0],
                ["α = 0", "α = 0.50", "ReCAP", "Plus"] if not i else [""] * 4,
            )
            ax.set_ylim(-0.50, 3.5)
            ax.set_xlim(0, right)
            ax.set_xticks(ticks)
            ax.tick_params(axis="y", length=0)
            ax.grid(axis="x")
            for j, a in enumerate(new + ["PLUS"]):
                x = val("NEW", a, m)
                col = {"O1": blue, "PLUS": teal}.get(a, slate)
                ax.barh(
                    3 - j,
                    x,
                    height=0.49,
                    color=col if a != "PLUS" else "white",
                    edgecolor=col,
                    lw=0.92 if a == "PLUS" and x > 0 else 0,
                )
                ax.annotate(
                    f"{x:.2f}",
                    (x, 3 - j),
                    xytext=(3, 0),
                    textcoords="offset points",
                    va="center",
                    ha="left",
                    fontsize=8.25,
                    color=col,
                )
        save(out, f, 4)

    matrix()
    companion()


def allocation(out, mixtures, curves):
    """Figure 5. Reuse the same mixture weights and incidence curves as Table 8."""

    def get(arm, field):
        if field == "curve":
            return curves[arm].to_numpy()
        return mixtures.loc[arm, field]

    ink = "#142f40"
    muted = "#435c70"
    grid = "#d6e0e5"
    navy = "#125D9A"
    teal = "#007665"
    rust = "#af501e"
    palette = {"O1": navy, "HISTORY": teal, "RAND": rust}
    label = {"O1": "ReCAP", "HISTORY": "History", "RAND": "Random"}
    order = list(label)
    mpl.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "STIXGeneral", "DejaVu Serif"],
            "font.size": 9.0,
            "font.weight": "normal",
            "mathtext.fontset": "stix",
            "text.color": ink,
            "axes.labelcolor": ink,
            "axes.titleweight": "normal",
            "axes.labelweight": "normal",
            "axes.titlesize": 10.2,
            "axes.labelsize": 9.25,
            "axes.titlepad": 7,
            "axes.labelpad": 4,
            "axes.axisbelow": True,
            "axes.spines.right": False,
            "axes.spines.top": False,
            "axes.linewidth": 0.58,
            "axes.edgecolor": muted,
            "xtick.color": ink,
            "ytick.color": ink,
            "xtick.labelsize": 8.5,
            "ytick.labelsize": 8.5,
            "xtick.major.size": 2.5,
            "ytick.major.size": 2.5,
            "xtick.major.width": 0.6,
            "ytick.major.width": 0.6,
            "grid.linewidth": 0.44,
            "grid.color": grid,
            "legend.frameon": False,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "svg.fonttype": "none",
            "svg.hashsalt": "ReCAP-v88-revised",
            "figure.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )

    def performance():
        f = plt.figure(figsize=(7.2, 3.60), dpi=160)
        a = f.add_axes([0.089, 0.155, 0.443, 0.746])
        a.set_title("(a) Second Impact over time")
        a.set_xlim(0, 499)
        a.set_ylim(0, 25)
        a.set_xlabel("Elapsed time (ticks)")
        a.set_ylabel("Cumulative incidence (%)")
        a.set_yticks(range(0, 26, 5))
        a.set_xticks((0, 100, 167, 250, 334, 400, 499))
        a.grid(axis="y")
        for x in (167, 334):
            a.axvline(x, color="#9babb6", lw=0.61, ls=(0, (2, 2.8)), zorder=1)
        style = {"O1": "-", "HISTORY": (0, (4, 1.6)), "RAND": (0, (1.5, 1.45))}
        markers = {"O1": "o", "HISTORY": "D", "RAND": "s"}
        for k in order[::-1]:
            c = palette[k]
            y = get(k, "curve")
            a.step(
                np.arange(500),
                y,
                where="post",
                color=c,
                lw=1.48 if k == "O1" else 1.38,
                ls=style[k],
                clip_on=True,
            )
            a.plot(
                499,
                y[-1],
                marker=markers[k],
                color=c,
                mec="white",
                mew=0.44,
                ms=4.6,
                clip_on=False,
            )
            a.annotate(
                f"{y[-1]:.2f}%",
                (499, y[-1]),
                xytext=(4, 0),
                textcoords="offset points",
                va="center",
                color=c,
                fontsize=8.9,
                annotation_clip=False,
            )
        # Series key includes the integral over the full 499-tick horizon.
        a.add_patch(
            Rectangle(
                (0.018, 0.623),
                0.535,
                0.348,
                fc="white",
                ec="none",
                transform=a.transAxes,
                zorder=3,
            )
        )
        a.text(
            0.052,
            0.917,
            "Policy",
            ha="left",
            va="center",
            color=ink,
            transform=a.transAxes,
            zorder=4,
            fontsize=8.5,
        )
        a.text(
            0.523,
            0.917,
            "RMST$_2$ (ticks)",
            ha="right",
            va="center",
            color=ink,
            transform=a.transAxes,
            zorder=4,
            fontsize=8.5,
        )
        for i, k in enumerate(order):
            c = palette[k]
            h = 0.84 - 0.077 * i
            a.plot(
                [0.05, 0.14],
                [h, h],
                ls=style[k],
                lw=1.25,
                transform=a.transAxes,
                c=c,
                zorder=4,
            )
            a.plot(
                [0.095],
                [h],
                marker=markers[k],
                ms=3.2,
                mew=0,
                c=c,
                transform=a.transAxes,
                zorder=4,
            )
            a.text(
                0.16,
                h,
                label[k],
                color=c,
                va="center",
                transform=a.transAxes,
                fontsize=8.5,
                zorder=4,
            )
            a.text(
                0.523,
                h,
                f"{get(k, 'rmst2'):.2f}",
                color=c,
                ha="right",
                va="center",
                transform=a.transAxes,
                fontsize=8.5,
                zorder=4,
            )
        for i, (y0, m, title) in enumerate(
            [
                (0.608, "down", "(b) Mission downtime (ticks)"),
                (0.155, "lwf", "(c) Weighted work loss (points)"),
            ]
        ):
            ax = f.add_axes([0.695, y0, 0.278, 0.293])
            ax.set_title(title)
            ax.set_xlim(0, 17.2)
            ax.set_ylim(2.5, -0.5)
            ax.set_yticks(range(3), [label[k] for k in order])
            ax.tick_params(axis="y", length=0, pad=4.2)
            ax.set_xticks([0, 4, 8, 12, 16])
            ax.grid(axis="x")
            for j, k in enumerate(order):
                c = palette[k]
                val = get(k, m)
                ax.get_yticklabels()[j].set_color(c)
                ax.barh(j, val, height=0.55, color=c, zorder=2)
                ax.annotate(
                    f"{val:.2f}",
                    (val, j),
                    xytext=(3, 0),
                    textcoords="offset points",
                    va="center",
                    ha="left",
                    color=c,
                    fontsize=8.6,
                )
        save(out, f, 5)

    performance()


def render(out, profile, summary, mixtures, curves):
    for font in [Path("/mnt/c/Windows/Fonts/times.ttf"), Path("C:/Windows/Fonts/times.ttf")]:
        if font.is_file():
            font_manager.fontManager.addfont(str(font))
            break
    with mpl.rc_context():
        profiles(out, profile)
    with mpl.rc_context():
        admission(out, summary)
    with mpl.rc_context():
        allocation(out, mixtures, curves)
