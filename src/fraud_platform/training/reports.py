"""Figures and tables of a training run. They hold aggregates and never transactions."""

import math
from collections.abc import Sequence

from matplotlib.figure import Figure

from fraud_platform.evaluation.metrics import CalibrationBin
from fraud_platform.evaluation.sensitivity import ScenarioResult

INK = "#191919"
SECONDARY_INK = "#666666"
GRID = "#efefef"
SERIES = "#257de0"


def _figure(width: float, height: float, title: str) -> Figure:
    figure = Figure(figsize=(width, height), dpi=150, layout="constrained", facecolor="white")
    axes = figure.add_subplot()
    axes.set_title(title, color=INK, loc="left", fontsize=11)
    axes.spines[["top", "right", "left", "bottom"]].set_visible(False)
    axes.tick_params(colors=SECONDARY_INK, length=0)
    axes.set_axisbelow(True)
    return figure


def calibration_figure(table: Sequence[CalibrationBin], title: str) -> Figure:
    figure = _figure(5.5, 5, title)
    axes = figure.axes[0]
    axes.grid(color=GRID)
    axes.plot([0, 1], [0, 1], color=SECONDARY_INK, linewidth=1)
    axes.annotate(
        "perfect calibration", (0.62, 0.66), color=SECONDARY_INK, rotation=45, ha="center"
    )
    axes.scatter(
        [group.mean_score for group in table],
        [group.fraud_rate for group in table],
        s=40,
        color=SERIES,
        edgecolors="white",
    )
    axes.set_xlabel("Mean predicted probability", color=SECONDARY_INK)
    axes.set_ylabel("Observed fraud rate", color=SECONDARY_INK)
    return figure


def sensitivity_figure(results: Sequence[ScenarioResult], title: str) -> Figure:
    figure = _figure(7, 0.4 * len(results) + 1.2, title)
    axes = figure.axes[0]
    axes.grid(axis="x", color=GRID)
    bars = axes.barh(
        [result.scenario for result in results],
        [result.total_cost for result in results],
        height=0.6,
        color=SERIES,
    )
    axes.bar_label(bars, fmt="{:,.0f}", padding=4, color=INK)
    axes.margins(x=0.12)
    axes.invert_yaxis()
    axes.set_xlabel("Simulated total cost", color=SECONDARY_INK)
    return figure


def _threshold(value: float) -> str:
    return f"{value:.4f}" if math.isfinite(value) else "off"


def sensitivity_table(results: Sequence[ScenarioResult]) -> str:
    lines = [
        "| Scenario | Total cost | Fraud loss | False declines | Reviews | Review from "
        "| Decline from |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for result in results:
        lines.append(
            f"| {result.scenario} | {result.total_cost:,.0f} | {result.fraud_loss:,.0f} "
            f"| {result.false_declines:,} | {result.reviews:,} "
            f"| {_threshold(result.review_threshold)} "
            f"| {_threshold(result.decline_threshold)} |"
        )
    return "\n".join(lines) + "\n"
