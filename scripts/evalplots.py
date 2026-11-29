"""Thesis figures drawn only from the CSV files written by the notebooks.

Common rules (thesis, section 9.2 of the work plan): PDF and 300 DPI PNG, white
background, Polish axis labels with units, decimal comma, no title inside the
image (the title goes into ``\\caption``), width designed for ``\\linewidth``
(155 mm text block of the WUT template), fonts of at least 9 pt.

Colours follow a validated categorical palette in a fixed order; one colour per
series is used consistently across the thesis:

* positive pairs / TPR - slot 1 (blue), negative pairs / FPR - slot 2 (orange);
* single-series charts use slot 1;
* figures with more than three categories use small multiples or a sequential
  single-hue ramp instead of extra hues.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable, Sequence

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter  # noqa: E402

TEXT_WIDTH_IN = 155 / 25.4  # WUT template: A4, 25 mm margins, 5 mm binding
SERIES = ("#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4")
INK = "#0b0b0b"
INK_2 = "#52514e"
GRID = "#d9d8d4"
THRESHOLD_STYLE = {
    0.10: {"color": "#8a8985", "linestyle": ":", "label": "0,10"},
    0.25: {"color": "#52514e", "linestyle": "--", "label": "0,25"},
    0.40: {"color": "#8a8985", "linestyle": "-.", "label": "0,40"},
    0.60: {"color": INK, "linestyle": "-", "label": "0,60"},
}
# Polish names shown on the figures; the code identifier goes underneath in
# parentheses because the text refers to it (as W8 does with score_ms).
COHORT_PL = {
    "ref": "referencje",
    "exact_dup": "kopie binarne",
    "augmented": "kopie przekształcone",
    "distractor": "obrazy rozpraszające",
}
LABEL_PL = {
    "TP_dedup": "trafny duplikat",
    "TP_substitute": "trafna podmiana",
    "FP_dedup": "błędny duplikat",
    "FP_substitute": "błędna podmiana",
    "FN": "pominięty duplikat",
    "TN": "trafny zapis",
    "failed": "błąd pliku",
}
STAGE_PL = {
    "chunk": "indeks fragmentów",
    "full_hash": "pełny skrót",
    "similarity": "podobieństwo",
    "upload": "zapis",
    "retire": "usunięcie poprzednika",
}
OUTCOME_PL = {
    "inserted": "zapisane",
    "hash_duplicate": "kopie binarne",
    "semantic_duplicate": "duplikaty semantyczne",
    "replaced": "podmiany",
}


def with_id(
    names: dict[str, str], key: str, wrap: bool = False, inline: bool = False
) -> str:
    """Polish name with the code identifier in parentheses.

    The identifier goes on the next line unless ``inline``; ``wrap`` also
    breaks a name longer than 14 characters after its first word.
    """
    name = names.get(key, key)
    if wrap and len(name) > 14:
        name = name.replace(" ", "\n", 1)
    return f"{name} ({key})" if inline else f"{name}\n({key})"


def setup_style() -> None:
    """Applies the shared Matplotlib style (white, recessive grid, 9 pt)."""
    plt.rcParams.update(
        {
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
            "font.size": 9,
            "axes.labelsize": 9,
            "xtick.labelsize": 8.5,
            "ytick.labelsize": 8.5,
            "legend.fontsize": 8.5,
            "axes.edgecolor": INK_2,
            "axes.labelcolor": INK,
            "xtick.color": INK_2,
            "ytick.color": INK_2,
            "axes.grid": True,
            "grid.color": GRID,
            "grid.linewidth": 0.6,
            "axes.axisbelow": True,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "lines.linewidth": 1.6,
            "legend.frameon": False,
            "pdf.fonttype": 42,
        }
    )


def pl_number(value: float, decimals: int | None = None) -> str:
    """Formats a number with a decimal comma (``0.6`` -> ``0,6``)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "–"
    text = f"{value:.{decimals}f}" if decimals is not None else f"{value:g}"
    return text.replace(".", ",").replace("-", "−")


def pl_percent(value: float, decimals: int = 1) -> str:
    """Formats a fraction as a percentage with a decimal comma."""
    return pl_number(value * 100, decimals) + "%"


def comma_axis(axis, log: bool = False) -> None:
    """Uses decimal commas on an axis (linear or logarithmic)."""

    def fmt(x: float, _pos: int) -> str:
        if log:
            if x <= 0:
                return ""
            exponent = math.log10(x)
            if abs(exponent - round(exponent)) > 1e-9:
                return ""
            k = int(round(exponent))
            if -2 <= k <= 4:
                return pl_number(10.0**k if k >= 0 else round(10.0**k, -k))
            return f"$10^{{{k}}}$".replace("-", "−")
        return pl_number(round(x, 10))

    axis.set_major_formatter(FuncFormatter(fmt))
    if log:
        axis.set_major_locator(LogLocator(base=10))
        axis.set_minor_formatter(NullFormatter())


def save(fig, out_dir: Path, name: str) -> list[Path]:
    """Writes ``name.pdf`` and ``name.png`` (300 DPI) and closes nothing."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for ext in ("pdf", "png"):
        path = out_dir / f"{name}.{ext}"
        fig.savefig(path, dpi=300, bbox_inches="tight", facecolor="white")
        paths.append(path)
    return paths


def _threshold_lines(ax, thresholds: Iterable[float], vertical: bool = True) -> None:
    for t in thresholds:
        style = THRESHOLD_STYLE.get(round(t, 2), {"color": INK_2, "linestyle": "--"})
        kwargs = {"color": style["color"], "linestyle": style["linestyle"], "lw": 1.0}
        if vertical:
            ax.axvline(t, **kwargs)
        else:
            ax.axhline(t, **kwargs)


# ---------------------------------------------------------------------------
# W1-W3 - pair-level threshold analysis
# ---------------------------------------------------------------------------
def plot_distance_hist(
    panels: Sequence[tuple[str, pd.DataFrame]],
    thresholds=(0.25, 0.60),
    log_y: Sequence[bool] | None = None,
):
    """W1: step histograms of d_cos for positive and negative pairs.

    Each panel takes a frame with columns ``label`` (1 positive, 0 negative)
    and ``d_cos``; densities are normalised separately per class. ``log_y``
    puts a panel's density axis on a log scale (G1: on DISC the narrow peak
    of the negatives would otherwise flatten the positives).
    """
    setup_style()
    fig, axes = plt.subplots(
        1, len(panels), figsize=(TEXT_WIDTH_IN, 2.9), sharey=False, squeeze=False
    )
    bins = np.linspace(0.0, 1.2, 49)
    logs = list(log_y) if log_y is not None else [False] * len(panels)
    for ax, (title, frame), log in zip(axes[0], panels, logs):
        counts = []
        for label, colour, name in (
            (1, SERIES[0], "pary pozytywne"),
            (0, SERIES[1], "pary negatywne"),
        ):
            values = frame.loc[frame["label"] == label, "d_cos"].to_numpy()
            counts.append(f"{len(values):,}".replace(",", " "))
            ax.hist(
                values,
                bins=bins,
                density=True,
                histtype="step",
                linewidth=1.6,
                color=colour,
                label=name,
            )
        _threshold_lines(ax, thresholds)
        ax.set_xlim(0, 1.2)
        ax.set_xlabel(r"odległość kosinusowa $d_{\cos}$")
        ax.set_title(
            f"{title} (P = {counts[0]}, N = {counts[1]})",
            loc="left",
            fontsize=8.5,
            color=INK,
        )
        comma_axis(ax.xaxis)
        if log:
            ax.set_yscale("log")
            ax.set_ylabel("gęstość (skala log.)")
            comma_axis(ax.yaxis, log=True)
        else:
            ax.set_ylabel("gęstość")
            comma_axis(ax.yaxis)
    handles, labels = axes[0][0].get_legend_handles_labels()
    for t in thresholds:
        style = THRESHOLD_STYLE[round(t, 2)]
        handles.append(
            plt.Line2D(
                [], [], color=style["color"], linestyle=style["linestyle"], lw=1.0
            )
        )
        labels.append(f"próg {style['label']}")
    fig.legend(handles, labels, loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    return fig


def plot_roc(panels: Sequence[tuple]):
    """W2: ROC curves with the reported thresholds marked.

    A panel is ``(title, roc_frame, points_frame, auc[, options])``:
    ``roc_frame`` has ``fpr``/``tpr`` columns, ``points_frame``
    ``threshold``/``fpr``/``tpr``. ``options`` may set ``log_fpr`` (default
    True) and a ``note`` printed in the panel. G2: on DISC every reported
    threshold has FPR = 0, which a log axis cannot show, so that panel uses a
    linear axis and states the zero-FPR range in the note.
    """
    setup_style()
    fig, axes = plt.subplots(
        1, len(panels), figsize=(TEXT_WIDTH_IN, 2.8), squeeze=False
    )
    for ax, panel in zip(axes[0], panels):
        title, roc, points, auc = panel[:4]
        options = panel[4] if len(panel) > 4 else {}
        log_fpr = options.get("log_fpr", True)
        n_neg = int(points.attrs.get("n_neg", 0) or 0)
        floor = (1.0 / n_neg / 2 if n_neg else 1e-6) if log_fpr else 0.0
        fpr = np.clip(roc["fpr"].to_numpy(), floor, 1.0)
        ax.step(fpr, roc["tpr"], where="post", color=SERIES[0])
        for _, row in points.iterrows():
            x = max(row["fpr"], floor)
            ax.plot(
                [x],
                [row["tpr"]],
                marker="o",
                ms=5,
                color=SERIES[0],
                mec="white",
                mew=1.2,
                zorder=5,
            )
            ax.annotate(
                "t = " + pl_number(row["threshold"], 2),
                (x, row["tpr"]),
                textcoords="offset points",
                xytext=(
                    7,
                    ((9 if row["tpr"] < 0.06 else 0) if row["fpr"] <= floor else -9)
                    if log_fpr
                    else 0,
                ),
                va="center",
                fontsize=7.5,
                color=INK_2,
            )
        if log_fpr:
            ax.set_xscale("log")
            ax.set_xlim(floor, 1.0)
            ax.set_xlabel("FPR (skala logarytmiczna)")
            comma_axis(ax.xaxis, log=True)
        else:
            ax.set_xlim(-0.02, 1.0)
            ax.set_xlabel("FPR")
            comma_axis(ax.xaxis)
        if options.get("note"):
            ax.text(
                0.97,
                0.45,
                options["note"],
                transform=ax.transAxes,
                ha="right",
                va="center",
                fontsize=7.5,
                color=INK_2,
            )
        ax.set_ylim(-0.02, 1.04)
        ax.set_ylabel("TPR (czułość)")
        comma_axis(ax.yaxis)
        ax.set_title(
            f"{title}, AUC = {pl_number(auc, 4)}", loc="left", fontsize=8.5, color=INK
        )
    fig.tight_layout()
    return fig


def plot_rates(panels: Sequence[tuple], marker: float = 0.60):
    """W3: TPR(t) and FPR(t) of pairs with 95% bands, optionally with X1.

    A panel is ``(title, sweep[, nn_sweep])``. Bands come from the group
    bootstrap when ``sweep`` has ``*_boot_low``/``*_boot_high`` columns and
    from the Wilson interval otherwise (G3). ``nn_sweep`` adds the share of
    images with an image of another group within t (``new_false``), the rate
    at which the gateway would match a new product to another one (X1). The
    legend sits below the panels so that it hides no curve.
    """
    setup_style()
    fig, axes = plt.subplots(
        1, len(panels), figsize=(TEXT_WIDTH_IN, 2.9), squeeze=False
    )
    handles: dict[str, object] = {}
    for ax, panel in zip(axes[0], panels):
        title, sweep = panel[:2]
        nn = panel[2] if len(panel) > 2 else None
        t = sweep["threshold"]
        boot = "tpr_boot_low" in sweep.columns
        for col, colour, name in (
            ("tpr", SERIES[0], "TPR (pary)"),
            ("fpr", SERIES[1], "FPR (pary)"),
        ):
            low, high = (
                (f"{col}_boot_low", f"{col}_boot_high")
                if boot
                else (
                    f"{col}_low",
                    f"{col}_high",
                )
            )
            ax.fill_between(t, sweep[low], sweep[high], color=colour, alpha=0.18, lw=0)
            (line,) = ax.plot(t, sweep[col], color=colour)
            handles.setdefault(name, line)
        if nn is not None:
            name = "zdjęcia z innym produktem w odległości ≤ t"
            ax.fill_between(
                nn["threshold"],
                nn["new_false_low"],
                nn["new_false_high"],
                color=SERIES[2],
                alpha=0.18,
                lw=0,
            )
            (line,) = ax.plot(
                nn["threshold"], nn["new_false"], color=SERIES[2], linestyle="--"
            )
            handles.setdefault(name, line)
        _threshold_lines(ax, [marker])
        ax.set_xlim(0, 1.2)
        ax.set_ylim(0, 1.02)
        ax.set_xlabel(r"próg $t$ (maksymalna $d_{\cos}$)")
        ax.set_ylabel("odsetek")
        comma_axis(ax.xaxis)
        comma_axis(ax.yaxis)
        ax.set_title(title, loc="left", fontsize=8.5, color=INK)
    style = THRESHOLD_STYLE[round(marker, 2)]
    handles[f"próg {style['label']}"] = plt.Line2D(
        [], [], color=style["color"], linestyle=style["linestyle"], lw=1.0
    )
    fig.legend(
        list(handles.values()),
        list(handles),
        loc="lower center",
        ncol=2,
        bbox_to_anchor=(0.5, -0.02),
    )
    fig.tight_layout(rect=(0, 0.15, 1, 1))
    return fig


# ---------------------------------------------------------------------------
# W5-W10 - pipeline evaluation (eval_meta)
# ---------------------------------------------------------------------------
LABEL_ORDER = (
    "TP_dedup",
    "TP_substitute",
    "FP_dedup",
    "FP_substitute",
    "FN",
    "TN",
    "failed",
)
COHORT_ORDER = ("ref", "exact_dup", "augmented", "distractor")


def label_table(events: pd.DataFrame) -> pd.DataFrame:
    """Cohort x label counts (the numeric table that accompanies W5)."""
    table = pd.crosstab(events["cohort"], events["label"])
    return table.reindex(index=COHORT_ORDER, columns=LABEL_ORDER, fill_value=0)


def plot_label_matrix(events: pd.DataFrame):
    """W5: matrix of pipeline verdicts (single-hue sequential ramp + numbers).

    Labels are the rows and cohorts the columns, so the long label names fit.
    """
    setup_style()
    table = label_table(events).T
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 3.1))
    values = table.to_numpy()
    shown = np.where(values > 0, np.log1p(values), np.nan)
    ax.imshow(
        shown,
        cmap="Blues",
        aspect="auto",
        vmin=0,
        vmax=np.nanmax(shown) * 1.15 if np.isfinite(np.nanmax(shown)) else 1,
    )
    for i in range(values.shape[0]):
        for j in range(values.shape[1]):
            v = int(values[i, j])
            dark = v > 0 and np.log1p(v) > 0.6 * np.nanmax(shown)
            ax.text(
                j,
                i,
                str(v),
                ha="center",
                va="center",
                color="white" if dark else INK,
                fontsize=9,
            )
    ax.set_xticks(
        range(len(COHORT_ORDER)),
        [with_id(COHORT_PL, k, wrap=True) for k in COHORT_ORDER],
    )
    ax.set_yticks(
        range(len(LABEL_ORDER)),
        [with_id(LABEL_PL, k, inline=True) for k in LABEL_ORDER],
    )
    ax.tick_params(axis="both", labelrotation=0, labelsize=8)
    ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_xlabel("kohorta")
    ax.set_ylabel("etykieta zdarzenia")
    fig.tight_layout()
    return fig


def full_hash_ran(events: pd.DataFrame) -> pd.Series:
    """Files the full_hash stage actually hashed.

    The stage returns at once when the first-chunk lookup missed, but that
    still logs up to about 2 ms on Windows, so the duration cannot tell a skip
    from work. Below 512 KiB the first CDC chunk is the whole file, so a chunk
    hit is a bit-identical copy; the files that ended as hash_duplicate are
    therefore the ones hashed (in the mode-A runs of 29.11.2026 every skip
    logged at most 1.8 ms and every hash at least 7.9 ms).
    """
    return (events["outcome"] == "hash_duplicate") & events["full_hash_ms"].notna()


def funnel_table(events: pd.DataFrame) -> pd.DataFrame:
    """Files entering and finishing at each stage (the table for W6)."""
    n = len(events)
    ok = events[events["outcome"] != "failed"]
    hash_dup = int((ok["outcome"] == "hash_duplicate").sum())
    sem_dup = int((ok["outcome"] == "semantic_duplicate").sum())
    stored = int(ok["outcome"].isin(["inserted", "replaced"]).sum())
    retire = int(events["retire_ms"].notna().sum()) if "retire_ms" in events else 0
    similarity_in = int(events["similarity_ms"].notna().sum())
    rows = [
        ("chunk", int(events["chunk_ms"].notna().sum()), 0),
        ("full_hash", int(full_hash_ran(events).sum()), hash_dup),
        ("similarity", similarity_in, sem_dup),
        ("upload", int(events["upload_ms"].notna().sum()), stored),
        ("retire", retire, 0),
    ]
    out = pd.DataFrame(rows, columns=["etap", "wchodzi", "konczy"])
    out.attrs["total"] = n
    out.attrs["before_ai_share"] = hash_dup / len(ok) if len(ok) else math.nan
    return out


def plot_funnel(events: pd.DataFrame):
    """W6: number of files entering each stage and finishing on it."""
    setup_style()
    table = funnel_table(events)
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 2.9))
    y = np.arange(len(table))[::-1]
    ax.barh(
        y,
        table["wchodzi"],
        color=SERIES[0],
        height=0.55,
        label="pliki wchodzące do etapu",
    )
    ax.barh(
        y,
        table["konczy"],
        color=SERIES[1],
        height=0.55,
        label="pliki, dla których etap kończy decyzję",
    )
    for yi, (_, row) in zip(y, table.iterrows()):
        ax.text(
            row["wchodzi"],
            yi,
            f" {row['wchodzi']}",
            va="center",
            ha="left",
            color=INK,
            fontsize=8.5,
        )
    ax.set_yticks(y, [with_id(STAGE_PL, s) for s in table["etap"]])
    ax.tick_params(axis="y", labelsize=8)
    ax.set_xlabel("liczba plików")
    ax.set_xlim(0, table["wchodzi"].max() * 1.12)
    comma_axis(ax.xaxis)
    ax.legend(loc="lower right")
    fig.tight_layout()
    return fig


def stage_long(events: pd.DataFrame) -> pd.DataFrame:
    """Long table (stage, duration) of stages that actually did work."""
    rows = []
    for stage in ("chunk", "full_hash", "similarity", "upload", "retire"):
        col = f"{stage}_ms"
        if col not in events:
            continue
        values = events[col].dropna()
        if stage == "full_hash":
            values = events.loc[full_hash_ran(events), col]
        rows.extend((stage, float(v)) for v in values if v > 0)
    return pd.DataFrame(rows, columns=["stage", "ms"])


def stage_stats(events: pd.DataFrame) -> pd.DataFrame:
    """Median and p95 duration per stage (the table for W7)."""
    long = stage_long(events)
    stats = long.groupby("stage")["ms"].agg(
        n="count", mediana="median", p95=lambda s: s.quantile(0.95)
    )
    return stats.reindex([s for s in STAGE_PL if s in stats.index])


def plot_stage_box(events: pd.DataFrame):
    """W7: box plot of per-file stage durations on a log axis."""
    setup_style()
    long = stage_long(events)
    order = [s for s in STAGE_PL if s in set(long["stage"])]
    data = [long.loc[long["stage"] == s, "ms"].to_numpy() for s in order]
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 2.7))
    box = ax.boxplot(
        data,
        vert=True,
        widths=0.5,
        patch_artist=True,
        showfliers=True,
        flierprops={
            "marker": ".",
            "markersize": 3,
            "markerfacecolor": SERIES[0],
            "markeredgecolor": "none",
            "alpha": 0.5,
        },
        medianprops={"color": INK, "lw": 1.4},
    )
    for patch in box["boxes"]:
        patch.set_facecolor("#cfe0f6")
        patch.set_edgecolor(SERIES[0])
    ax.set_xticks(
        range(1, len(order) + 1), [with_id(STAGE_PL, s, wrap=True) for s in order]
    )
    ax.set_yscale("log")
    comma_axis(ax.yaxis, log=True)
    ax.set_ylabel("czas etapu na plik [ms]")
    ax.set_xlabel("etap potoku bramy")
    fig.tight_layout()
    return fig


def plot_ai_times(events: pd.DataFrame):
    """W8: distribution of the AI worker components per image."""
    setup_style()
    cols = [
        ("score_ms", "ocena jakości\n(score_ms)"),
        ("embed_ms", "wektor SSCD\n(embed_ms)"),
        ("resolve_ms", "decyzja w PG\n(resolve_ms)"),
    ]
    data = [events[c].dropna().to_numpy() for c, _ in cols]
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 2.6))
    box = ax.boxplot(
        data,
        widths=0.5,
        patch_artist=True,
        flierprops={
            "marker": ".",
            "markersize": 3,
            "markerfacecolor": SERIES[0],
            "markeredgecolor": "none",
            "alpha": 0.5,
        },
        medianprops={"color": INK, "lw": 1.4},
    )
    for patch in box["boxes"]:
        patch.set_facecolor("#cfe0f6")
        patch.set_edgecolor(SERIES[0])
    ax.set_xticks(range(1, len(cols) + 1), [name for _, name in cols])
    ax.set_yscale("log")
    comma_axis(ax.yaxis, log=True)
    ax.set_ylabel("czas na obraz [ms]")
    fig.tight_layout()
    return fig


def plot_ai_host_times(frame: pd.DataFrame):
    """W8 (host variant): InfoGain score and SSCD embedding time per image.

    Left: box plots of both steps; right: time against the number of pixels of
    the original image (log axes), one colour per step.
    """
    setup_style()
    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(TEXT_WIDTH_IN, 2.7), gridspec_kw={"width_ratios": [1, 1.6]}
    )
    cols = [
        ("score_ms", "ocena jakości\n(score_ms)"),
        ("embed_ms", "wektor SSCD\n(embed_ms)"),
    ]
    box = ax1.boxplot(
        [frame[c].to_numpy() for c, _ in cols],
        widths=0.5,
        patch_artist=True,
        flierprops={
            "marker": ".",
            "markersize": 3,
            "markerfacecolor": INK_2,
            "markeredgecolor": "none",
        },
        medianprops={"color": INK, "lw": 1.4},
    )
    for patch, colour in zip(box["boxes"], SERIES[:2]):
        patch.set_facecolor(colour)
        patch.set_alpha(0.35)
        patch.set_edgecolor(colour)
    ax1.set_xticks([1, 2], [name for _, name in cols])
    ax1.set_yscale("log")
    comma_axis(ax1.yaxis, log=True)
    ax1.set_ylabel("czas na obraz [ms]")
    for (col, name), colour in zip(cols, SERIES[:2]):
        ax2.scatter(
            frame["pixels"],
            frame[col],
            s=4,
            color=colour,
            lw=0,
            alpha=0.7,
            label=name.split("\n")[0],
        )
    ax2.set_xscale("log")
    ax2.set_yscale("log")
    comma_axis(ax2.xaxis, log=True)
    comma_axis(ax2.yaxis, log=True)
    ax2.set_xlabel("liczba pikseli oryginału [px]")
    ax2.set_ylabel("czas na obraz [ms]")
    ax2.legend(loc="upper left", markerscale=3)
    fig.tight_layout()
    return fig


def plot_throughput(runs: pd.DataFrame, grpc_threads: int = 4):
    """W9: images per second vs ``--workers`` (mean +- standard deviation)."""
    setup_style()
    stats = (
        runs.groupby("workers")["images_per_second"]
        .agg(["mean", "std", "count"])
        .reset_index()
    )
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 2.6))
    ax.errorbar(
        stats["workers"],
        stats["mean"],
        yerr=stats["std"].fillna(0),
        color=SERIES[0],
        marker="o",
        ms=5,
        capsize=3,
        lw=1.6,
        label="średnia ± odch. std.",
    )
    ax.axvline(grpc_threads, color=INK_2, linestyle="--", lw=1.0)
    ax.set_ylim(0, float((stats["mean"] + stats["std"].fillna(0)).max()) * 1.25)
    ax.annotate(
        f"{grpc_threads} wątki gRPC AI Workera",
        (grpc_threads, 0.06),
        xycoords=("data", "axes fraction"),
        xytext=(4, 0),
        textcoords="offset points",
        va="bottom",
        fontsize=8,
        color=INK_2,
    )
    ax.set_xticks(stats["workers"])
    ax.set_xlabel("liczba zadań bramy (--workers)")
    ax.set_ylabel("przepustowość [obrazy/s]")
    comma_axis(ax.yaxis)
    ax.legend(loc="upper left")
    fig.tight_layout()
    return fig


def plot_size_vs_time(events: pd.DataFrame):
    """W10: total stage time vs file size, one small panel per outcome."""
    setup_style()
    outcomes = [
        o
        for o in ("inserted", "hash_duplicate", "semantic_duplicate", "replaced")
        if (events["outcome"] == o).any()
    ]
    fig, axes = plt.subplots(
        1,
        len(outcomes),
        figsize=(TEXT_WIDTH_IN, 2.4),
        sharex=True,
        sharey=True,
        squeeze=False,
    )
    sizes = events["size_bytes"].clip(lower=1) / 1024
    times = events["stages_total_ms"].clip(lower=1e-3)
    for ax, outcome in zip(axes[0], outcomes):
        mask = events["outcome"] == outcome
        ax.scatter(sizes[~mask], times[~mask], s=3, color=GRID, lw=0)
        ax.scatter(sizes[mask], times[mask], s=5, color=SERIES[0], lw=0)
        ax.set_xscale("log")
        ax.set_yscale("log")
        comma_axis(ax.xaxis, log=True)
        comma_axis(ax.yaxis, log=True)
        ax.set_title(
            f"{with_id(OUTCOME_PL, outcome, wrap=True)}\nn = {int(mask.sum())}",
            fontsize=8,
            loc="left",
            color=INK,
        )
        ax.set_xlabel("rozmiar pliku [KiB]")
    axes[0][0].set_ylabel("łączny czas etapów [ms]")
    fig.tight_layout()
    return fig


# ---------------------------------------------------------------------------
# R7 - InfoGain trade-off (equation eq:quality-tradeoff)
# ---------------------------------------------------------------------------
def plot_infogain_region():
    """R7: advantage in sharpness/contrast required for a smaller version to win.

    With q_res of the stored version equal to 1, the new version wins when
    0.3 dq_sharp + 0.2 dq_con > 0.5 (1 - q_res_new). The left side cannot
    exceed 0.5, so the shaded area is where a win is possible.
    """
    setup_style()
    q = np.linspace(0, 1, 201)
    need = 0.5 * (1 - q)
    fig, ax = plt.subplots(figsize=(TEXT_WIDTH_IN, 3.1))
    ax.fill_between(
        q,
        need,
        0.5,
        color=SERIES[0],
        alpha=0.15,
        lw=0,
        label="obszar możliwej wygranej nowej wersji",
    )
    ax.plot(
        q,
        need,
        color=SERIES[0],
        label=r"wymagana przewaga $0{,}5\,(1-q^{n}_{\mathrm{res}})$",
    )
    ax.axhline(
        0.5,
        color=INK_2,
        linestyle="--",
        lw=1.0,
        label=r"maksimum $0{,}3\,\Delta q_{\mathrm{sharp}}+0{,}2\,\Delta q_{\mathrm{con}}=0{,}5$",
    )
    qx = 1280 * 960 / (3840 * 2160)
    ax.plot(
        [qx],
        [0.5 * (1 - qx)],
        marker="o",
        ms=6,
        color=SERIES[1],
        mec="white",
        mew=1.2,
        zorder=5,
    )
    ax.annotate(
        "1280×960: "
        + r"$q^{n}_{\mathrm{res}}\approx$"
        + " "
        + pl_number(qx, 3)
        + "\nwymagana przewaga ≈ "
        + pl_number(0.5 * (1 - qx), 3),
        (qx, 0.5 * (1 - qx)),
        xytext=(28, -42),
        textcoords="offset points",
        fontsize=8,
        color=INK,
        arrowprops={"arrowstyle": "-", "color": INK_2, "lw": 0.8},
    )
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 0.56)
    ax.set_xlabel(
        r"$q^{n}_{\mathrm{res}}$ nowej wersji (przy $q^{o}_{\mathrm{res}}=1$)"
    )
    ax.set_ylabel(r"$0{,}3\,\Delta q_{\mathrm{sharp}}+0{,}2\,\Delta q_{\mathrm{con}}$")
    comma_axis(ax.xaxis)
    comma_axis(ax.yaxis)
    fig.legend(loc="lower center", ncol=2, fontsize=8, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.12, 1, 1))
    return fig


def show(fig) -> None:
    """Displays a saved figure in the notebook without ``plt.show()`` (E10)."""
    try:
        from IPython.display import display

        display(fig)
    finally:
        plt.close(fig)
