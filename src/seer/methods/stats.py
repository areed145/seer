"""The statistics the methods share, without a dependency on a numerical library."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

LEVEL = 0.9  # every range is two-sided 90 %


def median(xs: Sequence[float]) -> float:
    s, n = sorted(xs), len(xs)
    return (s[(n - 1) // 2] + s[n // 2]) / 2


def quantile(xs: Sequence[float], q: float) -> float:
    s = sorted(xs)
    at = q * (len(s) - 1)
    i = min(int(at), len(s) - 2) if len(s) > 1 else 0
    return s[i] + (at - i) * (s[min(i + 1, len(s) - 1)] - s[i])


def _rising(f: Callable[[float], float], want: float) -> float:
    """Where a rising function of a positive number reaches ``want``."""
    low, high = 0.0, 1.0
    while f(high) < want:
        low, high = high, high * 2
    for _ in range(80):
        mid = (low + high) / 2
        low, high = (mid, high) if f(mid) < want else (low, mid)
    return (low + high) / 2


def student_t(dof: int, level: float = LEVEL) -> float:
    """The t that a share ``level`` of Student's distribution lies within, either side (Abramowitz and Stegun 26.7.3, 26.7.4)."""

    def within(t: float) -> float:
        angle = math.atan(t / math.sqrt(dof))
        c = math.cos(angle) ** 2
        term, total = (math.cos(angle), 0.0) if dof % 2 else (1.0, 0.0)
        for k in range(dof // 2):
            total += term
            term *= c * ((2 * k + 2) / (2 * k + 3) if dof % 2 else (2 * k + 1) / (2 * k + 2))
        return 2 / math.pi * (angle + math.sin(angle) * total) if dof % 2 else math.sin(angle) * total

    return _rising(within, level)


def chi_square(pairs: int, p: float) -> float:
    """The ``p`` quantile of chi-square with ``2 * pairs`` degrees of freedom."""

    def below(x: float) -> float:
        half = x / 2
        if half <= 0:
            return 0.0
        return 1 - sum(math.exp(i * math.log(half) - half - math.lgamma(i + 1)) for i in range(pairs))

    return _rising(below, p)


@dataclass(frozen=True)
class Line:
    """A least squares straight line."""

    n: int
    at: float  # where the line starts, at x = 0
    slope: float
    mean_x: float
    mean_y: float
    spread: float  # sum of squares of x about its mean
    left: float  # sum of squares the line leaves

    def __call__(self, x: float) -> float:
        return self.at + self.slope * x


def line(xs: Sequence[float], ys: Sequence[float]) -> Line:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    spread = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / spread if spread else 0.0
    at = my - slope * mx
    return Line(n, at, slope, mx, my, spread, sum((y - at - slope * x) ** 2 for x, y in zip(xs, ys, strict=True)))


def weibull(gaps: Sequence[float]) -> tuple[float, float]:
    """Shape and characteristic life, by median ranks regressed x on y (IEC 61649)."""
    n = len(gaps)
    xs = [math.log(g) for g in sorted(gaps)]
    ys = [math.log(-math.log(1 - (i + 0.7) / (n + 0.4))) for i in range(n)]
    fit = line(ys, xs)
    return 1 / fit.slope, math.exp(fit.at)


def weibull_shape_range(shape: float, n: int, level: float = LEVEL, draws: int = 1000) -> tuple[float, float]:
    """The range of a fitted shape. Fitted over true has the same distribution whatever the truth is, so it is drawn once, from
    a fixed seed: the same inputs always give the same range."""
    rng = random.Random(n)
    ratios = [weibull([rng.expovariate(1.0) for _ in range(n)])[0] for _ in range(draws)]
    return shape / quantile(ratios, 0.5 + level / 2), shape / quantile(ratios, 0.5 - level / 2)


def solve(rows: Sequence[Sequence[float]], ys: Sequence[float]) -> list[float] | None:
    """Least squares over several columns, by the normal equations. None when the columns can't be told apart."""
    n = len(rows[0])
    a = [
        [sum(r[i] * r[j] for r in rows) for j in range(n)] + [sum(r[i] * y for r, y in zip(rows, ys, strict=True))]
        for i in range(n)
    ]
    size = [a[i][i] for i in range(n)]
    for i in range(n):
        if a[i][i] <= 1e-6 * size[i]:  # what is left of a column once the ones before it are taken out
            return None
        for j in range(n):
            if j != i:
                f = a[j][i] / a[i][i]
                a[j] = [x - f * y for x, y in zip(a[j], a[i], strict=True)]
    return [a[i][n] / a[i][i] for i in range(n)]
