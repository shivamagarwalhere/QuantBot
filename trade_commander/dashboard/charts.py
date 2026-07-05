"""Small inline SVG chart helpers for the local dashboard."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ChartSeries:
    """One line on an inline SVG chart."""

    name: str
    values: list[float | None]
    color: str


def line_chart_svg(
    series: Sequence[ChartSeries],
    width: int = 760,
    height: int = 260,
) -> str:
    """Render a simple local SVG line chart."""

    values = [value for item in series for value in item.values if value is not None]
    if not values:
        return ""

    minimum = min(values)
    maximum = max(values)
    if maximum == minimum:
        maximum += 1
        minimum -= 1

    padding = 24
    inner_width = width - padding * 2
    inner_height = height - padding * 2
    count = max((len(item.values) for item in series), default=1)
    denominator = max(count - 1, 1)

    paths = []
    labels = []
    for item in series:
        points = []
        for index, value in enumerate(item.values):
            if value is None:
                continue
            x = padding + index / denominator * inner_width
            y = padding + (maximum - value) / (maximum - minimum) * inner_height
            points.append(f"{x:.1f},{y:.1f}")
        if len(points) >= 2:
            paths.append(
                "<polyline "
                f"points=\"{' '.join(points)}\" "
                f"fill=\"none\" stroke=\"{item.color}\" stroke-width=\"2\" />",
            )
            labels.append(
                f"<span><i style=\"background:{item.color}\"></i>{_escape(item.name)}</span>",
            )

    if not paths:
        return ""

    return (
        "<div class=\"chart-wrap\">"
        f"<svg viewBox=\"0 0 {width} {height}\" role=\"img\" aria-label=\"Chart\">"
        f"<rect x=\"0\" y=\"0\" width=\"{width}\" height=\"{height}\" rx=\"8\" />"
        f"<line x1=\"{padding}\" y1=\"{height - padding}\" "
        f"x2=\"{width - padding}\" y2=\"{height - padding}\" />"
        f"<line x1=\"{padding}\" y1=\"{padding}\" "
        f"x2=\"{padding}\" y2=\"{height - padding}\" />"
        f"{''.join(paths)}"
        "</svg>"
        f"<div class=\"chart-legend\">{''.join(labels)}</div>"
        "</div>"
    )


def _escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
