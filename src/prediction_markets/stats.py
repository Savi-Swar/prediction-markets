"""Statistics used by all three questions: cluster bootstrap, clustered OLS, Holm."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray
from scipy import stats as sps


def _codes(clusters: ArrayLike) -> tuple[NDArray[np.int64], int]:
    _, inv = np.unique(np.asarray(clusters), return_inverse=True)
    return inv.astype(np.int64), int(inv.max()) + 1 if inv.size else 0


def cluster_bootstrap_ratio(
    num: ArrayLike,
    den: ArrayLike,
    clusters: ArrayLike,
    *,
    n_boot: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> dict[str, float]:
    """Percentile CI for sum(num)/sum(den), resampling whole clusters with replacement.

    With den = 1 per row this is a cluster-bootstrapped mean.
    """
    num_a = np.asarray(num, dtype=float)
    den_a = np.asarray(den, dtype=float)
    codes, k = _codes(clusters)
    if k < 2:
        raise ValueError("need at least two clusters")
    sn = np.bincount(codes, weights=num_a, minlength=k)
    sd = np.bincount(codes, weights=den_a, minlength=k)
    rng = np.random.default_rng(seed)
    est = sn.sum() / sd.sum()
    boots = np.empty(n_boot)
    for b in range(n_boot):
        w = np.bincount(rng.integers(0, k, k), minlength=k)
        boots[b] = (w @ sn) / (w @ sd)
    lo, hi = np.quantile(boots, [alpha / 2, 1 - alpha / 2])
    return {
        "estimate": float(est),
        "ci_low": float(lo),
        "ci_high": float(hi),
        "se": float(boots.std(ddof=1)),
        "n_rows": int(num_a.size),
        "n_clusters": k,
        "n_boot": n_boot,
        "seed": seed,
    }


def cluster_bootstrap_diff(
    x: ArrayLike,
    group: ArrayLike,
    clusters: ArrayLike,
    *,
    n_boot: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> dict[str, float]:
    """mean(x | group==1) - mean(x | group==0), clusters resampled jointly for both groups."""
    xa = np.asarray(x, dtype=float)
    g = np.asarray(group).astype(bool)
    codes, k = _codes(clusters)
    s1 = np.bincount(codes[g], weights=xa[g], minlength=k)
    n1 = np.bincount(codes[g], minlength=k).astype(float)
    s0 = np.bincount(codes[~g], weights=xa[~g], minlength=k)
    n0 = np.bincount(codes[~g], minlength=k).astype(float)
    rng = np.random.default_rng(seed)
    est = s1.sum() / n1.sum() - s0.sum() / n0.sum()
    boots = np.empty(n_boot)
    for b in range(n_boot):
        w = np.bincount(rng.integers(0, k, k), minlength=k)
        boots[b] = (w @ s1) / (w @ n1) - (w @ s0) / (w @ n0)
    lo, hi = np.quantile(boots, [alpha / 2, 1 - alpha / 2])
    p_two = 2 * min((boots <= 0).mean(), (boots >= 0).mean())
    return {
        "estimate": float(est),
        "ci_low": float(lo),
        "ci_high": float(hi),
        "se": float(boots.std(ddof=1)),
        "p_boot_two_sided": float(min(1.0, p_two)),
        "n_clusters": k,
        "n_boot": n_boot,
        "seed": seed,
    }


@dataclass(frozen=True)
class OLSResult:
    coef: NDArray[np.float64]
    se: NDArray[np.float64]
    cov: NDArray[np.float64]
    n: int
    n_clusters: int
    wald_p: float  # joint test that all coefficients are zero

    def as_dict(self, names: list[str]) -> dict[str, object]:
        return {
            "coef": dict(zip(names, map(float, self.coef), strict=True)),
            "se": dict(zip(names, map(float, self.se), strict=True)),
            "n": self.n,
            "n_clusters": self.n_clusters,
            "wald_p_all_zero": self.wald_p,
        }


def ols_clustered(y: ArrayLike, X: ArrayLike, clusters: ArrayLike) -> OLSResult:
    """OLS with CR1 cluster-robust covariance (Stata's small-sample correction).

    The joint Wald test of all coefficients = 0 uses an F(k, G-1) reference, as Stata does
    for clustered regressions (BDW report this F-test for the Mincer-Zarnowitz null).
    """
    ya = np.asarray(y, dtype=float)
    Xa = np.asarray(X, dtype=float)
    n, k = Xa.shape
    codes, g = _codes(clusters)
    xtx_inv = np.linalg.inv(Xa.T @ Xa)
    beta = xtx_inv @ Xa.T @ ya
    resid = ya - Xa @ beta
    scores = np.zeros((g, k))
    np.add.at(scores, codes, Xa * resid[:, None])
    meat = scores.T @ scores
    c = (g / (g - 1)) * ((n - 1) / (n - k))
    cov = c * xtx_inv @ meat @ xtx_inv
    se = np.sqrt(np.diag(cov))
    wald = float(beta @ np.linalg.solve(cov, beta)) / k
    p = float(sps.f.sf(wald, k, g - 1))
    return OLSResult(beta, se, cov, n, g, p)


def mincer_zarnowitz(price_cents: ArrayLike, won: ArrayLike, clusters: ArrayLike) -> OLSResult:
    """BDW eq. 3: (Y - P) = alpha + psi * P, both in cents; null alpha = psi = 0."""
    p = np.asarray(price_cents, dtype=float)
    y = 100.0 * np.asarray(won, dtype=float) - p
    X = np.column_stack([np.ones_like(p), p])
    return ols_clustered(y, X, clusters)


def holm(pvalues: dict[str, float], alpha: float = 0.05) -> dict[str, dict[str, float | bool]]:
    """Holm-Bonferroni step-down: adjusted p-values and reject flags."""
    items = sorted(pvalues.items(), key=lambda kv: kv[1])
    m = len(items)
    out: dict[str, dict[str, float | bool]] = {}
    running = 0.0
    for i, (name, p) in enumerate(items):
        adj = min(1.0, max(running, (m - i) * p))
        running = adj
        out[name] = {"p": p, "p_holm": adj, "reject": adj <= alpha}
    return out
