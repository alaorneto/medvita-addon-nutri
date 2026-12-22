"""SVG charts drawn on the server (plan, section 12): axes, bands, lines and points with CSS classes only.

No ``style=``, no script, no external library; every text is escaped. A page always shows the same
values in a table next to the chart (RNF-16). The colours come from ``static/med_nutrition/med_nutrition.css``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from django.template.defaultfilters import floatformat
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

from .calc import growth

WIDTH, HEIGHT = 640, 280
LEFT, RIGHT, TOP, BOTTOM = 52, 16, 16, 36


def _scale(value: float, low: float, high: float, start: float, end: float) -> float:
    if high == low:
        return (start + end) / 2
    return start + (value - low) * (end - start) / (high - low)


def _day(moment: datetime) -> str:
    """The day of an instant on the clock of the page (the clinic's), as in the table beside the chart."""
    return timezone.localtime(moment).strftime("%d/%m/%Y")


def _frame(label: str, body: list[str], y_low: float, y_high: float, x_labels: list[tuple[float, str]]) -> SafeString:
    lines = [
        f'<svg class="mn-chart" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{escape(label)}" '
        'xmlns="http://www.w3.org/2000/svg">',
        f'<line class="mn-axis" x1="{LEFT}" y1="{HEIGHT - BOTTOM}" x2="{WIDTH - RIGHT}" y2="{HEIGHT - BOTTOM}"/>',
        f'<line class="mn-axis" x1="{LEFT}" y1="{TOP}" x2="{LEFT}" y2="{HEIGHT - BOTTOM}"/>',
    ]
    for fraction in (0, 0.5, 1):
        value = y_low + (y_high - y_low) * fraction
        y = _scale(value, y_low, y_high, HEIGHT - BOTTOM, TOP)
        lines.append(
            f'<text class="mn-tick" x="{LEFT - 6}" y="{y + 4:.1f}" text-anchor="end">{floatformat(value, 1)}</text>'
        )
    for x, text in x_labels:
        lines.append(f'<text class="mn-tick" x="{x:.1f}" y="{HEIGHT - 12}" text-anchor="middle">{escape(text)}</text>')
    lines += body
    lines.append("</svg>")
    return mark_safe("".join(lines))  # noqa: S308 - built here from numbers and escaped text only


def line_chart(points: Sequence[tuple[datetime, Decimal]], *, unit: str) -> SafeString:
    """A line with one point per value over time; one point draws a single dot, none an empty frame."""
    if not points:
        return _frame(unit, [], 0, 1, [])
    xs = [item[0].timestamp() for item in points]
    ys = [float(item[1]) for item in points]
    y_low, y_high = min(ys), max(ys)
    margin = max((y_high - y_low) * 0.1, 1.0)
    y_low, y_high = y_low - margin, y_high + margin
    coords = [
        (_scale(x, min(xs), max(xs), LEFT + 12, WIDTH - RIGHT - 12), _scale(y, y_low, y_high, HEIGHT - BOTTOM, TOP))
        for x, y in zip(xs, ys, strict=True)
    ]
    body = []
    if len(coords) > 1:
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in coords)
        body.append(f'<polyline class="mn-line" points="{path}"/>')
    for (x, y), (moment, value) in zip(coords, points, strict=True):
        body.append(
            f'<circle class="mn-point" cx="{x:.1f}" cy="{y:.1f}" r="4"><title>'
            f"{escape(_day(moment))}: {floatformat(value, -2)} {escape(unit)}</title></circle>"
        )
    labels = [(coords[0][0], _day(points[0][0]))]
    if len(points) > 1:
        labels.append((coords[-1][0], _day(points[-1][0])))
    return _frame(unit, body, y_low, y_high, labels)


def growth_curves(indicator: str, *, sex: str, points: Sequence[tuple[Decimal, Decimal, Decimal]]) -> SafeString:
    """The WHO lines z −3 to +3 over the ages of the points (in days), with the patient's points on top."""
    ages = [int(item[0]) for item in points]
    start = max(0, min(ages) - 180)
    end = max(ages) + 180
    limit = growth.STANDARDS_LAST_DAY if growth.FILES[indicator][1] is None else 228 * 30
    end = min(end, limit)
    samples = [start + (end - start) * step // 24 for step in range(25)]
    lines: dict[int, list[tuple[int, float]]] = {z: [] for z in (-3, -2, 0, 2, 3)}
    for day in samples:
        try:
            l_value, m, s = growth.lms(indicator, sex=sex, age_days=day)
        except ValueError:
            continue
        for z in lines:
            lines[z].append((day, float(growth._measure_at(l_value, m, s, z))))
    every = [value for series in lines.values() for _day, value in series] + [float(item[1]) for item in points]
    y_low, y_high = min(every) * 0.95, max(every) * 1.05

    def xy(day: float, value: float) -> tuple[float, float]:
        return (
            _scale(day, start, end, LEFT + 6, WIDTH - RIGHT - 6),
            _scale(value, y_low, y_high, HEIGHT - BOTTOM, TOP),
        )

    body = []
    for z, series in lines.items():
        path = " ".join("{:.1f},{:.1f}".format(*xy(day, value)) for day, value in series)
        kind = "mn-median" if z == 0 else ("mn-sd2" if abs(z) == 2 else "mn-sd3")
        body.append(f'<polyline class="mn-curve {kind}" points="{path}"><title>z {z:+d}</title></polyline>')
    for day, value, z in points:
        x, y = xy(float(day), float(value))
        body.append(
            f'<circle class="mn-point" cx="{x:.1f}" cy="{y:.1f}" r="4"><title>'
            f"{escape(str(value))} (z {escape(str(z))})</title></circle>"
        )
    years = [(xy(day, y_low)[0], f"{floatformat(day / 365.25, 1)} a") for day in (start, end)]
    return _frame(str(growth.INDICATORS[indicator][0]), body, y_low, y_high, years)
