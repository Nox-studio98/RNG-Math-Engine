"""Statistics helpers (no SciPy dependency) and RNG quality tests."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

from .rng import RNG


# ------------------------------------------------------------ distributions
def _gammainc_upper_reg(a: float, x: float) -> float:
    """Q(a, x) = Gamma(a, x) / Gamma(a), regularized upper incomplete gamma."""
    if x < 0 or a <= 0:
        raise ValueError("invalid arguments")
    if x == 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:  # series for P, then 1 - P
        ap, s, d = a, 1.0 / a, 1.0 / a
        for _ in range(10_000):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-15:
                break
        return max(0.0, 1.0 - s * math.exp(-x + a * math.log(x) - gln))
    # continued fraction (Lentz)
    tiny = 1e-300
    b = x + 1 - a
    c = 1 / tiny
    d = 1 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(stat: float, dof: int) -> float:
    """P(X >= stat) for X ~ chi-square(dof)."""
    return _gammainc_upper_reg(dof / 2, stat / 2)


def normal_sf(z: float) -> float:
    return 0.5 * math.erfc(z / math.sqrt(2))


# ----------------------------------------------------------------- RNG tests
@dataclass(frozen=True)
class TestResult:
    name: str
    statistic: float
    p_value: float
    detail: str = ""

    def passed(self, alpha: float = 0.01) -> bool:
        return self.p_value >= alpha


def chi_square_counts(counts: dict[int, int], n: int, name: str = "chi-square uniformity") -> TestResult:
    """Goodness of fit of observed counts over 0..n-1 to the uniform distribution."""
    total = sum(counts.values())
    expected = total / n
    stat = sum((counts.get(i, 0) - expected) ** 2 / expected for i in range(n))
    return TestResult(name, stat, chi2_sf(stat, n - 1), f"n={n}, samples={total}")


def chi_square_uniform(samples: list[int], n: int, name: str = "chi-square uniformity") -> TestResult:
    return chi_square_counts(Counter(samples), n, name)


def serial_pairs(samples: list[int], n: int) -> TestResult:
    """Chi-square over non-overlapping consecutive pairs: detects dependence between draws."""
    pairs = [samples[i] * n + samples[i + 1] for i in range(0, len(samples) - 1, 2)]
    r = chi_square_uniform(pairs, n * n, "serial pairs")
    return TestResult(r.name, r.statistic, r.p_value, f"n={n}, pairs={len(pairs)}")


def runs_up_down(samples: list[int]) -> TestResult:
    """Runs-up-and-down test on the direction of successive draws.

    Assumes continuous-like data: use a wide range (e.g. 2**31) so ties are negligible.
    """
    signs = [1 if b > a else -1 for a, b in zip(samples, samples[1:]) if a != b]
    n = len(signs) + 1
    runs = 1 + sum(1 for a, b in zip(signs, signs[1:]) if a != b)
    mean = (2 * n - 1) / 3
    var = (16 * n - 29) / 90
    z = (runs - mean) / math.sqrt(var)
    return TestResult("runs up/down", z, 2 * normal_sf(abs(z)), f"runs={runs}, expected={mean:.1f}")


def bit_frequency(samples: list[int], bits: int) -> TestResult:
    """Monobit test over the low `bits` bits of each sample (use n = power of two)."""
    ones = sum(bin(s).count("1") for s in samples)
    total = len(samples) * bits
    z = (ones - total / 2) / math.sqrt(total / 4)
    return TestResult("monobit", z, 2 * normal_sf(abs(z)), f"ones={ones}/{total}")


def gap_test(samples: list[int], n: int, lo: int, hi: int) -> TestResult:
    """Knuth gap test: lengths of gaps between values falling in [lo, hi)."""
    p = (hi - lo) / n
    expected_gaps = len(samples) * p
    max_gap = 1  # last bin is the ">= max_gap" tail; keep every bin's expectation >= 5
    while expected_gaps * (1 - p) ** (max_gap + 1) >= 5 and max_gap < 60:
        max_gap += 1
    gaps: Counter = Counter()
    g = 0
    for x in samples:
        if lo <= x < hi:
            gaps[min(g, max_gap)] += 1
            g = 0
        else:
            g += 1
    total = sum(gaps.values())
    probs = [p * (1 - p) ** k for k in range(max_gap)] + [(1 - p) ** max_gap]
    stat = sum((gaps.get(k, 0) - total * q) ** 2 / (total * q) for k, q in enumerate(probs))
    return TestResult(f"gap test [0,{n}) in [{lo},{hi})", stat, chi2_sf(stat, max_gap), f"gaps={total}")


def permutation_test(samples: list[int], t: int = 3) -> TestResult:
    """Ordering of non-overlapping t-tuples (wide range, ties negligible): all t! orders equally likely."""
    counts: Counter = Counter()
    for i in range(0, len(samples) - t + 1, t):
        block = samples[i:i + t]
        counts[tuple(sorted(range(t), key=block.__getitem__))] += 1
    k = math.factorial(t)
    total = sum(counts.values())
    stat = sum((c - total / k) ** 2 / (total / k) for c in counts.values()) + (k - len(counts)) * total / k
    return TestResult(f"permutation test t={t}", stat, chi2_sf(stat, k - 1), f"tuples={total}")


def birthday_spacings(rng: RNG, m: int = 512, days_bits: int = 24, trials: int = 500) -> TestResult:
    """Diehard birthday spacings: duplicate spacings among m birthdays in 2**days_bits days
    are ~Poisson(m^3 / (4 * 2**days_bits)). Chi-square on the observed counts."""
    days = 1 << days_bits
    lam = m ** 3 / (4 * days)
    counts: Counter = Counter()
    for _ in range(trials):
        b = sorted(rng.randbelow(days) for _ in range(m))
        sp = [b[0]] + [b[i] - b[i - 1] for i in range(1, m)]
        sp.sort()
        dup = sum(1 for i in range(1, m) if sp[i] == sp[i - 1])
        counts[dup] += 1
    # bins 0..K-1 and a tail bin, each with expected count >= 5
    probs, k = [], 0
    while True:
        q = math.exp(-lam) * lam ** k / math.factorial(k)
        if trials * q < 5 and k > lam:
            break
        probs.append(q)
        k += 1
    probs.append(1 - sum(probs))
    obs = [counts.get(i, 0) for i in range(len(probs) - 1)]
    obs.append(trials - sum(obs))
    stat = sum((o - trials * q) ** 2 / (trials * q) for o, q in zip(obs, probs))
    return TestResult("birthday spacings", stat, chi2_sf(stat, len(probs) - 1), f"lambda={lam:.2f}, trials={trials}")


def run_battery(rng: RNG, n_values=(2, 7, 32, 100, 256), samples: int = 200_000) -> list[TestResult]:
    results = []
    for n in n_values:
        xs = [rng.randbelow(n) for _ in range(samples)]
        results.append(chi_square_uniform(xs, n, f"chi-square uniformity [0,{n})"))
        if n * n <= samples // 10:
            results.append(serial_pairs(xs, n))
        if n & (n - 1) == 0 and n > 1:
            results.append(bit_frequency(xs, n.bit_length() - 1))
        results.append(gap_test(xs, n, 0, max(1, n // 2)))
    wide = [rng.randbelow(1 << 31) for _ in range(samples)]
    results.append(runs_up_down(wide))
    results.append(permutation_test(wide, 3))
    results.append(permutation_test(wide, 4))
    results.append(birthday_spacings(rng))
    return results


def export_raw(rng: RNG, path: str, n_bytes: int) -> None:
    """Write RNG output as raw bytes (each byte = randbelow(256)) for external suites:
    dieharder -a -g 201 -f FILE, NIST SP 800-22 STS, TestU01 (Rabbit/Alphabit on files)."""
    with open(path, "wb") as fh:
        remaining = n_bytes
        while remaining:
            k = min(remaining, 1 << 16)
            fh.write(bytes(rng.randbelow(256) for _ in range(k)))
            remaining -= k


def export_scaled(rng: RNG, path: str, n: int, count: int) -> None:
    """Write scaled values in [0, n) one per line — tests the mapping, not just the raw source."""
    with open(path, "w") as fh:
        for _ in range(count):
            fh.write(f"{rng.randbelow(n)}\n")
