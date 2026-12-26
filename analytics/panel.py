"""Small, dependency-light two-way fixed-effects (TWFE) regression with cluster-robust inference.

Why not statsmodels with C(unit)+C(time) dummies? With 400+ restaurants x 180 days that design matrix is huge and
slow. Absorbing the fixed effects by iterative demeaning gives the identical slope coefficients in seconds.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats


def _demean(mat: np.ndarray, groups: list[np.ndarray], iters: int = 200, tol: float = 1e-9) -> np.ndarray:
    """Alternating-projection removal of several sets of fixed effects (exact for balanced panels)."""
    x = mat.astype(float).copy()
    for _ in range(iters):
        prev = x.copy()
        for g in groups:
            counts = np.bincount(g)
            for j in range(x.shape[1]):
                sums = np.bincount(g, weights=x[:, j])
                x[:, j] -= (sums / counts)[g]
        if np.max(np.abs(x - prev)) < tol:
            break
    return x


def twfe(df: pd.DataFrame, y: str, xs: list[str], unit: str, time: str, cluster: str | None = None,
         extra_fe: list[str] | None = None) -> pd.DataFrame:
    """OLS of y on xs with unit and time fixed effects. Returns coef, se, t, p, ci_low, ci_high per regressor.

    Standard errors are clustered (default: by unit) with the G/(G-1) small-sample correction and
    t(G-1) critical values, which matters when G is small (e.g. 9 cities).
    """
    cluster = cluster or unit
    fe_cols = [unit, time] + (extra_fe or [])
    groups = [pd.factorize(df[c])[0] for c in fe_cols]
    cols = [y] + xs
    mat = _demean(df[cols].to_numpy(dtype=float), groups)
    yv, X = mat[:, 0], mat[:, 1:]
    xtx_inv = np.linalg.inv(X.T @ X)
    beta = xtx_inv @ (X.T @ yv)
    resid = yv - X @ beta
    cl = pd.factorize(df[cluster])[0]
    G = cl.max() + 1
    meat = np.zeros((X.shape[1], X.shape[1]))
    for g in range(G):
        idx = cl == g
        s = X[idx].T @ resid[idx]
        meat += np.outer(s, s)
    V = xtx_inv @ meat @ xtx_inv * (G / (G - 1))
    se = np.sqrt(np.diag(V))
    t = beta / se
    dfree = G - 1
    crit = stats.t.ppf(0.975, dfree)
    out = pd.DataFrame({
        "term": xs, "coef": beta, "se": se, "t": t,
        "p": 2 * stats.t.sf(np.abs(t), dfree),
        "ci_low": beta - crit * se, "ci_high": beta + crit * se,
        "n_obs": len(df), "n_clusters": G,
    }).set_index("term")
    out.attrs["vcov"] = V
    return out


def wald_joint_zero(res: pd.DataFrame, terms: list[str]) -> tuple[float, float]:
    """Joint test that the named coefficients are all zero (cluster-robust F test). Returns (F, p)."""
    idx = [list(res.index).index(t) for t in terms]
    b = res["coef"].to_numpy()[idx]
    V = res.attrs["vcov"][np.ix_(idx, idx)]
    q = len(idx)
    F = float(b @ np.linalg.solve(V, b)) / q
    G = int(res["n_clusters"].iloc[0])
    return F, float(stats.f.sf(F, q, G - 1))
