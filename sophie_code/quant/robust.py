"""Robustness checks shared by research plugins (release 8 of the option research plan): a stationary block bootstrap
p-value and combinatorial purged cross-validation (CPCV) of a selection among variants, with the probability of
backtest overfitting (PBO).

Both work on daily return series already stored with the runs, so no engine is rerun:

    effective_trials(returns_by_trial)              Li-Ji effective number of independent trials, for the DSR
    bootstrap_pvalue(returns, benchmark=None)      P(mean (excess) daily return <= 0) under a stationary bootstrap
                                                    (Politis-Romano, mean block length ~ n^(1/3)): keeps volatility
                                                    clustering and the crash days together, unlike an i.i.d. resample
    cpcv_select(returns_by_variant, ...)            split the days into N groups; for every choice of k test groups,
                                                    pick the best variant on the other days (purged: `embargo` days
                                                    around each test block are dropped from training), score it on the
                                                    test days. Returns the out-of-sample score of the *selection*, its
                                                    spread over the C(N, k) paths, and PBO = the share of paths where
                                                    the chosen variant ranks in the bottom half out of sample
                                                    (Bailey, Borwein, Lopez de Prado & Zhu 2017)
"""

from __future__ import annotations

import itertools
import math


def _sortino(r) -> float:
    import numpy as np

    r = np.asarray(r, dtype=float)
    r = r[~np.isnan(r)]
    if len(r) < 10:
        return float("nan")
    down = r[r < 0]
    dd = math.sqrt((down ** 2).sum() / len(r)) if len(down) else 0.0
    return float(r.mean() / dd * math.sqrt(252)) if dd > 0 else float("nan")


def _sharpe(r) -> float:
    import numpy as np

    r = np.asarray(r, dtype=float)
    r = r[~np.isnan(r)]
    sd = r.std(ddof=1) if len(r) > 1 else 0.0
    return float(r.mean() / sd * math.sqrt(252)) if sd > 0 else float("nan")


SCORES = {"sortino": _sortino, "sharpe": _sharpe, "mean": lambda r: float(__import__("numpy").nanmean(r) * 252)}


def effective_trials(returns_by_trial) -> float:
    """Effective number of independent trials among correlated ones (Li & Ji 2005): from the eigenvalues lambda of the
    trials' correlation matrix, M_eff = sum over lambda of [lambda >= 1] + (lambda - floor(lambda)). Identical trials
    give 1, uncorrelated ones give their count. `returns_by_trial`: a DataFrame, one column of daily returns per trial."""
    import numpy as np
    import pandas as pd

    df = pd.DataFrame(returns_by_trial).fillna(0.0)
    df = df.loc[:, df.std() > 0]
    if df.shape[1] < 2:
        return float(df.shape[1])
    lam = np.clip(np.linalg.eigvalsh(np.corrcoef(df.to_numpy().T)), 0.0, None)
    return float(max(1.0, ((lam >= 1).astype(float) + (lam - np.floor(lam))).sum()))


def bootstrap_pvalue(returns, benchmark=None, n_boot: int = 2000, block: float | None = None, seed: int = 7) -> dict:
    """One-sided p-value that the mean daily return (minus `benchmark`'s, aligned by date, when given) is not positive,
    from a stationary block bootstrap of the centred series. Returns {"mean", "p_value", "block", "n"}."""
    import numpy as np
    import pandas as pd

    r = pd.Series(returns, dtype=float)
    if benchmark is not None:
        b = pd.Series(benchmark, dtype=float)
        j = pd.concat([r.rename("r"), b.rename("b")], axis=1, join="inner").dropna()
        x = (j["r"] - j["b"]).to_numpy()
    else:
        x = r.dropna().to_numpy()
    n = len(x)
    if n < 30:
        return {"mean": float(x.mean()) if n else float("nan"), "p_value": None, "block": None, "n": n}
    blk = block or max(2.0, n ** (1 / 3))
    p = 1.0 / blk
    rng = np.random.default_rng(seed)
    obs = x.mean()
    centred = x - obs
    means = np.empty(n_boot)
    for b in range(n_boot):
        idx = np.empty(n, dtype=int)
        i = rng.integers(n)
        for t in range(n):
            if t and rng.random() < p:
                i = rng.integers(n)
            idx[t] = i
            i = (i + 1) % n
        means[b] = centred[idx].mean()
    return {"mean": float(obs), "p_value": float((means >= obs).mean()), "block": float(blk), "n": int(n)}


def cpcv_select(returns_by_variant, n_groups: int = 10, k_test: int = 2, embargo: int = 5, score: str = "sortino") -> dict:
    """CPCV of choosing the best variant by `score` ("sortino", "sharpe", "mean"). `returns_by_variant`: a DataFrame,
    one column of daily returns per variant on a shared date index (NaN where a variant has no position is fine).
    Returns the median and quartiles of the chosen variant's out-of-sample score across paths, PBO, how often each
    variant was chosen, and the number of paths."""
    import numpy as np
    import pandas as pd

    df = pd.DataFrame(returns_by_variant).sort_index()
    if df.shape[1] < 2:
        raise ValueError("cpcv_select needs two or more variants")
    fn = SCORES[score]
    n = len(df)
    edges = np.linspace(0, n, n_groups + 1).astype(int)
    groups = [(edges[i], edges[i + 1]) for i in range(n_groups)]
    oos, logits, chosen = [], [], {}
    for test in itertools.combinations(range(n_groups), k_test):
        test_mask = np.zeros(n, dtype=bool)
        train_mask = np.ones(n, dtype=bool)
        for g in test:
            a, b = groups[g]
            test_mask[a:b] = True
            train_mask[max(a - embargo, 0):min(b + embargo, n)] = False  # purge and embargo around the test block
        train = df[train_mask]
        tst = df[test_mask]
        is_scores = train.apply(fn)
        if is_scores.isna().all():
            continue
        best = is_scores.idxmax()
        chosen[best] = chosen.get(best, 0) + 1
        os_scores = tst.apply(fn)
        oos.append(os_scores[best])
        rank = os_scores.rank(pct=True)[best]  # 1 = best out of sample
        rank = min(max(rank, 1e-6), 1 - 1e-6)
        logits.append(math.log(rank / (1 - rank)))
    oos = np.array([x for x in oos if x == x])
    return {"paths": len(logits), "oos_median": float(np.median(oos)) if len(oos) else None,
            "oos_q25": float(np.quantile(oos, 0.25)) if len(oos) else None,
            "oos_q75": float(np.quantile(oos, 0.75)) if len(oos) else None,
            "pbo": float(np.mean(np.array(logits) <= 0)) if logits else None,
            "chosen": dict(sorted(chosen.items(), key=lambda kv: -kv[1])), "score": score}
