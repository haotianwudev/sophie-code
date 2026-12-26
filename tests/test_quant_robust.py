"""quant/robust.py: the stationary bootstrap p-value and CPCV selection with PBO."""

from __future__ import annotations

import pytest

np = pytest.importorskip("numpy")
pd = pytest.importorskip("pandas")

from sophie_code.quant.robust import bootstrap_pvalue, cpcv_select  # noqa: E402


def test_bootstrap_separates_an_edge_from_noise():
    rng = np.random.default_rng(0)
    edge = pd.Series(0.001 + 0.01 * rng.standard_normal(2000))
    noise = pd.Series(0.01 * rng.standard_normal(2000))
    assert bootstrap_pvalue(edge, n_boot=400)["p_value"] < 0.01
    assert bootstrap_pvalue(noise, n_boot=400)["p_value"] > 0.05
    vs = bootstrap_pvalue(edge, benchmark=edge * 0.5, n_boot=400)
    assert vs["n"] == 2000 and vs["mean"] == pytest.approx(edge.mean() * 0.5)
    assert bootstrap_pvalue(edge.iloc[:10])["p_value"] is None


def test_cpcv_pbo_low_for_a_real_edge_high_for_pure_noise():
    rng = np.random.default_rng(1)
    days = pd.bdate_range("2015-01-01", periods=1500)
    noise = pd.DataFrame(0.01 * rng.standard_normal((1500, 12)), index=days, columns=[f"v{i}" for i in range(12)])
    real = noise.copy()
    real["v0"] += 0.0015                       # one variant has a persistent edge
    r_real = cpcv_select(real, n_groups=8, k_test=2)
    r_noise = cpcv_select(noise, n_groups=8, k_test=2)
    assert r_real["paths"] == 28 and r_real["pbo"] < 0.2 and next(iter(r_real["chosen"])) == "v0"
    assert r_noise["pbo"] > 0.3                # choosing among noise is overfitting
    with pytest.raises(ValueError):
        cpcv_select(noise[["v0"]])


def test_effective_trials_counts_near_copies_once():
    from sophie_code.quant.robust import effective_trials

    rng = np.random.default_rng(1)
    base = rng.standard_normal(1000)
    copies = pd.DataFrame({f"c{i}": base + 0.01 * rng.standard_normal(1000) for i in range(20)})
    indep = pd.DataFrame({f"i{i}": rng.standard_normal(1000) for i in range(20)})
    assert effective_trials(copies) < 3
    assert 15 < effective_trials(indep) < 20.5
    assert 15 < effective_trials(pd.concat([copies, indep], axis=1)) < 24
