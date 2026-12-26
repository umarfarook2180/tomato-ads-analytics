"""Bonus: budget optimiser.

Moves Boost budget towards segments with the best *incremental* ROAS (not the naive one), conservatively:
  * segment iROAS estimates come from the DiD segment model (res_iroas_segments) and are noisy, so they are
    shrunk towards the overall mean with an empirical-Bayes weight w = tau^2 / (tau^2 + se^2);
  * at most MAX_CUT of a segment's spend is removed and at most MAX_ADD is added (diminishing returns: we have
    no evidence that marginal iROAS stays constant at much higher spend);
  * total spend is held constant.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

MAX_CUT, MAX_ADD = 0.30, 0.30


def _shrink(seg: pd.DataFrame) -> pd.DataFrame:
    seg = seg.copy()
    seg["se_iroas"] = (seg.incremental_roas_high - seg.incremental_roas_low) / (2 * 1.96)
    overall = np.average(seg.incremental_roas, weights=seg.spend_inr)
    between = max(np.average((seg.incremental_roas - overall) ** 2, weights=seg.spend_inr) - np.mean(seg.se_iroas ** 2), 1e-4)
    w = between / (between + seg.se_iroas ** 2)
    seg["shrunk_iroas"] = overall + w * (seg.incremental_roas - overall)
    seg["shrinkage_weight"] = w
    return seg


def optimise(seg: pd.DataFrame) -> pd.DataFrame:
    seg = _shrink(seg).sort_values("shrunk_iroas").reset_index(drop=True)
    # Cochran's Q: are the segments' iROAS genuinely different, or is it noise?  If not, do not move money.
    w = 1 / seg.se_iroas ** 2
    xbar = np.average(seg.incremental_roas, weights=w)
    q = float((w * (seg.incremental_roas - xbar) ** 2).sum())
    p_het = float(stats.chi2.sf(q, len(seg) - 1))
    seg["heterogeneity_p"] = p_het
    seg["change_inr"] = 0.0
    if p_het <= 0.10:
        cut_cap = (seg.spend_inr * MAX_CUT).to_numpy()
        add_cap = (seg.spend_inr * MAX_ADD).to_numpy()
        below = (seg.shrunk_iroas < seg.shrunk_iroas.median()).to_numpy()
        above = ~below
        pool = cut_cap[below].sum()
        room = add_cap[above].sum()
        move = min(pool, room)
        if move > 0:
            seg.loc[below, "change_inr"] = -cut_cap[below] * move / pool
            wgt = (seg.loc[above, "shrunk_iroas"] - seg.shrunk_iroas.median() + 1e-6) * add_cap[above]
            alloc = np.minimum(move * wgt / wgt.sum(), add_cap[above])
            seg.loc[above, "change_inr"] = alloc * (move / alloc.sum())
    seg["change_pct"] = seg.change_inr / seg.spend_inr * 100
    seg["recommendation"] = np.where(seg.change_pct < -1, "Reduce", np.where(seg.change_pct > 1, "Increase", "Hold"))
    if p_het > 0.10:
        seg["recommendation"] = "Hold (differences not statistically distinguishable)"
    seg["recommended_spend_inr"] = seg.spend_inr + seg.change_inr
    seg["expected_incr_revenue_before_inr"] = seg.spend_inr * seg.shrunk_iroas
    seg["expected_incr_revenue_after_inr"] = seg.recommended_spend_inr * seg.shrunk_iroas
    return seg


def run_all(con) -> dict[str, pd.DataFrame]:
    segs = con.execute("select * from res_iroas_segments where dimension in ('city', 'cpc_bid_tier', 'objective')").df()
    frames = []
    for dim, g in segs.groupby("dimension"):
        o = optimise(g)
        frames.append(o[["dimension", "segment", "spend_inr", "naive_roas", "incremental_roas", "incremental_roas_low",
                         "incremental_roas_high", "shrunk_iroas", "heterogeneity_p", "recommendation", "change_inr", "change_pct",
                         "recommended_spend_inr", "expected_incr_revenue_before_inr", "expected_incr_revenue_after_inr"]])
    res = pd.concat(frames, ignore_index=True)
    return {"res_budget_optimizer": res}
