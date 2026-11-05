"""Learning components: calibration (point-in-time), drift, expectancy intervals, meta-labeling, secrets."""

from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest

from invest_agent.agents.tradeplan import PlanRules, Planner
from invest_agent.paper.learning import (BUCKETS, Calibrator, MetaLabeler, bootstrap_expectancy, cusum,
                                         execution_gap, trials_tried)
from invest_agent.paper.pipeline import TRIALS_REGISTRY
from invest_agent.paper.variants import VARIANTS


def test_trials_registry_counts_retired_challengers(tmp_path):
    reg = tmp_path / "trials.jsonl"
    assert trials_tried(reg) == 0
    reg.write_text('{"variant": "lab", "role": "lab"}\n{"variant": "a", "role": "challenger"}\n'
                   '{"variant": "a", "role": "challenger", "status": "retired"}\n'
                   '{"variant": "b", "role": "challenger", "status": "retired"}\n', encoding="utf-8")
    assert trials_tried(reg) == 2


def test_every_live_challenger_is_registered():
    """A variant cannot run without being counted in the multiple-testing correction."""
    import json
    rows = [json.loads(x) for x in TRIALS_REGISTRY.read_text(encoding="utf-8").splitlines() if x.strip()]
    registered = {r["variant"] for r in rows}
    assert {v.name for v in VARIANTS} <= registered
    assert trials_tried(TRIALS_REGISTRY) >= sum(v.role == "challenger" for v in VARIANTS)


def test_calibration_moves_toward_observed_hit_rate():
    obs = [(0.35, False)] * 40
    table = Calibrator(prior_weight=10).fit(obs)
    p = next(c for lo, hi, c in table if lo <= 0.35 < hi)
    assert p == pytest.approx(10 * 0.35 / 50)
    assert len(table) == len(BUCKETS) - 1


def test_calibration_is_point_in_time():
    t_old, t_new = ((0.0, 1.01, 0.5),), ((0.0, 1.01, 0.1),)
    pl = Planner(None, None, PlanRules(), 0.001, calibration_history=[(date(2026, 11, 3), t_old), (date(2026, 11, 10), t_new)])
    assert pl.rules_for(date(2026, 11, 3)).calibration == ()          # nothing learned before that day
    assert pl.rules_for(date(2026, 11, 10)).calibration == t_old      # a table learned that day is not used that day
    assert pl.rules_for(date(2026, 11, 11)).calibration == t_new


@dataclass
class O:
    realized_r: float
    exit_day: str
    entry_day: str = "2026-01-01"
    reason: str = "STOP"
    plan: dict = field(default_factory=dict)


def test_cusum_alarms_when_plans_underperform_their_estimates():
    bad = [O(-1.0, f"2026-01-{i + 1:02d}", plan={"expected_r": 0.3}) for i in range(10)]
    assert cusum(bad)["alarm"]
    ok = [O(0.3, f"2026-01-{i + 1:02d}", plan={"expected_r": 0.3}) for i in range(10)]
    assert not cusum(ok)["alarm"]


def test_expectancy_interval_verdicts():
    assert bootstrap_expectancy([-1.0] * 20 + [0.5] * 2)["verdict"] == "NEGATIVE"
    assert bootstrap_expectancy([1.0, -1.0] * 5)["verdict"] == "UNCLEAR"
    assert bootstrap_expectancy([1.0])["verdict"] == "TOO_FEW_TRADES"


def test_meta_labeler_waits_for_data_and_finds_a_real_pattern():
    assert MetaLabeler().evaluate([O(1, "2026-01-02")] * 10)["status"] == "INSUFFICIENT_DATA"
    d0 = date(2024, 1, 1)
    outs = []
    for i in range(300):
        good = i % 3 == 0  # wins exactly when expected_r is high: learnable
        outs.append(O(1.0 if good else -1.0, str(d0 + timedelta(days=2 * i + 1)), str(d0 + timedelta(days=2 * i)),
                      plan={"expected_r": 0.9 if good else -0.2, "reward_risk": 2.5, "p_target": 0.3, "entry": 100,
                            "atr": 2}))
    res = MetaLabeler(steps=150).evaluate(outs)
    assert res["status"] == "EVALUATED" and res["mean_auc"] > 0.9


def test_execution_gap():
    g = execution_gap([{"side": "BUY", "filled": True, "model_px": 100.0, "broker_px": 100.1},
                       {"side": "SELL", "filled": False}])
    assert g["unfilled_rate"] == 0.5 and g["avg_adverse_slippage_bps"] == pytest.approx(10.0)


def test_secretstore_refuses_the_keychain_in_ci(monkeypatch):
    """On GitHub Actions a secret must come from repository secrets, never a keychain."""
    import invest_agent.secretstore as ss

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv(ss.env_name("webull.sandbox.app_key"), raising=False)
    monkeypatch.setattr(ss, "_kr", lambda: pytest.fail("the keychain must not be read in CI"))
    with pytest.raises(ss.SecretMissing, match="GitHub secret"):
        ss.get("webull.sandbox.app_key")


def test_secretstore_never_returns_values_from_describe(monkeypatch):
    import invest_agent.secretstore as ss

    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)  # this test exercises the local keychain path

    store = {}

    class KR:
        def get_password(self, s, n):
            return store.get((s, n))

        def set_password(self, s, n, v):
            store[(s, n)] = v

        def delete_password(self, s, n):
            store.pop((s, n), None)

    monkeypatch.setattr(ss, "_kr", lambda: KR())
    with pytest.raises(ss.SecretMissing):
        ss.get("webull.sandbox.app_key")
    with pytest.raises(ValueError):
        ss.set_secret("bank.password", "x")
    ss.set_secret("webull.sandbox.app_key", "abcdef123456")
    assert ss.get("webull.sandbox.app_key") == "abcdef123456"
    assert ss.describe()["webull.sandbox.app_key"] is True
    assert "abcdef123456" not in str(ss.describe())
    assert ss.Redactor(["abcdef123456"])("key=abcdef123456") == "key=***REDACTED***"
