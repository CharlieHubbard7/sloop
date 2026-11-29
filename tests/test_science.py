"""Signal processing, staging accuracy on simulated nights, the cycle planner, and the wake policy's safety rules."""

import json
from collections import Counter
from datetime import datetime

import pytest

from sloop.science.cycles import (Night, build_profile, cycle_length_from_stages, parse_stages_json, plan_bedtime,
                                  predicted_cycle_ends)
from sloop.science.decision import WakePolicy
from sloop.science.signals import EpochBuilder, clean_rr, rmssd
from sloop.science.stager import DEEP, LIGHT, REM, WAKE, OnlineStager, StageEstimate
from sloop.sources.simulator import SimulatedNight

BED = 1_700_000_000 - 1_700_000_000 % 60


def test_rr_cleaning_drops_artifacts():
    rr = [1000, 1010, 990, 1005, 2500, 1000, 400, 995, 1500, 1002]
    assert clean_rr(rr) == [1000, 1010, 990, 1005, 1000, 995, 1002]
    assert rmssd([1000] * 20) == 0.0
    assert rmssd([1000, 1010] * 3) is None  # too few beats


def run_night(seed, hr_only=False, hours=8.0):
    n = SimulatedNight(bed_ts=BED, seed=seed)
    b, st = EpochBuilder(), OnlineStager()
    truth = []
    for t in range(BED, BED + int(hours * 3600), 300):
        hr, rr, g = n.samples(t, t + 300)
        if hr_only:
            rr, g = [], []
        b.add(hr, rr, g)
        for e in b.epochs():
            est = st.update(e)
            truth.append((n.stage_at(e.ts + 30), est))
    return n, st, truth


def test_stager_separates_deep_from_rem_on_simulated_nights():
    hits, totals = Counter(), Counter()
    for seed in (1, 2, 3):
        _, _, truth = run_night(seed)
        for t, est in truth:
            totals[t] += 1
            hits[t] += est.stage == t
    assert hits[DEEP] / totals[DEEP] > 0.7
    assert hits[REM] / totals[REM] > 0.7
    assert hits[LIGHT] / totals[LIGHT] > 0.6
    # The failure that matters most: calling deep sleep "light" would wake someone at the worst moment.
    confusions = Counter()
    for seed in (1, 2, 3):
        for t, est in run_night(seed)[2]:
            if t == DEEP:
                confusions[est.stage] += 1
    assert confusions[WAKE] == 0


def test_onset_is_detected_near_the_truth():
    n, st, _ = run_night(4, hours=3)
    assert st.onset_ts is not None
    assert abs(st.onset_ts - n.onset_ts) < 25 * 60


def test_stager_degrades_gracefully_with_heart_rate_only():
    _, _, truth = run_night(5, hr_only=True)
    deep = [est for t, est in truth if t == DEEP]
    assert sum(e.stage == DEEP for e in deep) / len(deep) > 0.5


def est(probs, stirring=False, ts=0):
    return StageEstimate(ts=ts, probs={WAKE: 0, LIGHT: 0, DEEP: 0, REM: 0, **probs}, stirring=stirring, has_signal=True)


def test_policy_never_fires_before_window_and_always_at_deadline():
    p = WakePolicy(window_start_ts=1000, deadline_ts=2800)
    assert not p.evaluate(999, est({WAKE: 1.0}, stirring=True), 10).fire
    assert p.evaluate(2800, est({DEEP: 1.0}), 10).fire
    assert p.evaluate(2800, None, None).reason == "deadline"
    assert p.evaluate(9999, None, None).fire


def test_policy_prefers_light_sleep_and_avoids_deep():
    p = WakePolicy(1000, 2800)
    assert not p.evaluate(1100, est({DEEP: 0.9, LIGHT: 0.1}), 30).fire
    assert not p.evaluate(1160, est({LIGHT: 0.9, DEEP: 0.05, REM: 0.05}, ts=1100), 30).fire  # confirming
    d = p.evaluate(1220, est({LIGHT: 0.9, DEEP: 0.05, REM: 0.05}, ts=1160), 30)
    assert d.fire and d.reason == "light"
    assert WakePolicy(1000, 2800).evaluate(1100, est({LIGHT: 0.5, WAKE: 0.5}, stirring=True), 30).reason == "stirring"


def test_policy_accepts_rem_only_late_in_window():
    p = WakePolicy(1000, 2800)
    assert not p.evaluate(1200, est({REM: 0.9, LIGHT: 0.1}), 30).fire
    assert p.evaluate(2300, est({REM: 0.9, LIGHT: 0.1}), 30).reason == "rem_end"


def test_policy_uses_cycle_timing_when_data_is_stale():
    p = WakePolicy(1000, 2800, cycle_ends=[1900])
    assert not p.evaluate(1500, est({LIGHT: 1.0}), 3600).fire
    assert p.evaluate(1850, est({LIGHT: 1.0}), 3600).reason == "cycle_end"


def test_sleep_debt_protects_the_first_half_of_the_window():
    p = WakePolicy(1000, 2800, debt_min=120)
    assert p.effective_start_ts == 1900
    assert not p.evaluate(1300, est({WAKE: 1.0}, stirring=True), 10).fire
    assert WakePolicy(1000, 2800, debt_min=120, debt_aware=False).effective_start_ts == 1000


def test_policy_end_to_end_never_wakes_from_deep_on_simulated_nights():
    stages = Counter()
    for seed in range(1, 9):
        n = SimulatedNight(bed_ts=BED, seed=seed)
        b, st = EpochBuilder(), OnlineStager()
        deadline = BED + 8 * 3600
        pol = WakePolicy(deadline - 1800, deadline)
        fired = None
        for t in range(BED, deadline + 60, 300):
            b.add(*n.samples(t, t + 300))
            for e in b.epochs():
                e_est = st.update(e)
                if fired is None and e.ts + 60 >= pol.window_start_ts:
                    d = pol.evaluate(e.ts + 60, e_est, 30)
                    if d.fire:
                        fired = (e.ts + 60, d.reason)
        assert fired is not None and fired[0] <= deadline
        stages[n.stage_at(fired[0])] += 1
    assert stages[DEEP] == 0


def test_cycle_length_from_hypnogram():
    t = 0
    stages = []
    for _ in range(4):
        stages += [(t, t + 70 * 60, "light"), (t + 70 * 60, t + 92 * 60, "rem")]
        t += 92 * 60
    assert cycle_length_from_stages(stages) == [92.0, 92.0, 92.0]
    assert parse_stages_json(json.dumps([{"start": 1, "end": 5, "stage": "REM"}])) == ((1, 5, "rem"),)
    assert parse_stages_json("garbage") == ()


def test_profile_defaults_and_personalization():
    now = 100 * 86400
    p = build_profile([], now)
    assert p.need_min == 480 and p.cycle_min == 90 and not p.personalized
    nights = [Night(now - d * 86400 - 30000, now - d * 86400, 400.0) for d in range(1, 15)]
    p = build_profile(nights, now)
    assert p.personalized and p.need_min == 420  # clamped to the 7 h floor
    short = [Night(now - d * 86400 - 20000, now - d * 86400, 300.0) for d in range(1, 8)]
    assert build_profile(short + nights[7:], now).debt_min > 60


def test_bedtime_plan_counts_whole_cycles():
    now = 100 * 86400
    prof = build_profile([], now)
    plan = plan_bedtime(datetime(2026, 12, 1, 7, 0), 30, prof)
    assert plan.cycles == 5 and plan.sleep_min == 450
    assert plan.bedtime == datetime(2026, 11, 30, 23, 5)  # 6:50 aim - 7h30 - 15 min latency
    assert plan.wind_down_at == datetime(2026, 11, 30, 22, 20)


def test_predicted_cycle_ends():
    assert predicted_cycle_ends(0, 90, 4 * 3600) == [85 * 60, 175 * 60]


def test_evidence_registry_is_complete_and_linked():
    from sloop.science.evidence import EVIDENCE, GRADES_ORDER, markdown

    ids = [e.id for e in EVIDENCE]
    assert len(ids) == len(set(ids))
    for e in EVIDENCE:
        assert e.grade in GRADES_ORDER
        assert e.finding and e.in_sloop
        assert all(r.url.startswith("https://") for r in e.refs)
        if e.grade != "Design choice":
            assert e.refs, e.id
    md = markdown()
    assert all(e.title in md for e in EVIDENCE)


def test_science_doc_is_in_sync():
    from pathlib import Path

    from sloop.science.evidence import markdown

    doc = Path(__file__).resolve().parents[1] / "docs" / "SCIENCE.md"
    assert doc.read_text() == markdown(), "Regenerate with: python -m sloop.science.evidence > docs/SCIENCE.md"


def test_heart_rate_only_never_wakes_from_deep():
    """WHOOP 5.0 on the bond-free stream: heart rate and R-R, no motion."""
    stages = Counter()
    for seed in range(1, 7):
        n = SimulatedNight(bed_ts=BED, seed=seed)
        b, st = EpochBuilder(), OnlineStager()
        deadline = BED + 8 * 3600
        pol = WakePolicy(deadline - 1800, deadline)
        fired = None
        for t in range(BED, deadline + 60, 300):
            hr, rr, _ = n.samples(t, t + 300)
            b.add(hr, rr, [])
            for e in b.epochs():
                e_est = st.update(e)
                if fired is None and e.ts + 60 >= pol.window_start_ts:
                    d = pol.evaluate(e.ts + 60, e_est, 30)
                    if d.fire:
                        fired = e.ts + 60
        stages[n.stage_at(fired)] += 1
    assert stages[DEEP] == 0, stages


def test_deep_sleep_at_wake_time_gets_grace_then_wakes():
    p = WakePolicy(1000, 2800, deep_grace_s=600)
    assert p.hard_deadline_ts == 3400
    d = p.evaluate(2800, est({DEEP: 0.9, LIGHT: 0.1}), 30)
    assert not d.fire and "deep sleep" in d.detail
    assert p.evaluate(3000, est({DEEP: 0.8, LIGHT: 0.2}), 30).fire is False
    d = p.evaluate(3060, est({LIGHT: 0.8, DEEP: 0.1, WAKE: 0.1}), 30)
    assert d.fire and d.reason == "light"
    p2 = WakePolicy(1000, 2800, deep_grace_s=600)
    assert p2.evaluate(3400, est({DEEP: 1.0}), 30).reason == "grace_end"  # never later than wake time + grace


def test_no_grace_means_wake_time_is_absolute():
    p = WakePolicy(1000, 2800, deep_grace_s=0)
    assert p.evaluate(2800, est({DEEP: 1.0}), 30).reason == "deadline"


def test_grace_does_not_apply_without_live_data():
    p = WakePolicy(1000, 2800, deep_grace_s=600)
    assert p.evaluate(2800, None, None).fire
    assert p.evaluate(2800, est({DEEP: 1.0}), 3600).fire  # stale data can't hold you past your wake time


def test_stale_data_never_fires_blind_over_a_known_deep_sleep():
    p = WakePolicy(1000, 2800, cycle_ends=[1900])
    deep = StageEstimate(ts=1700, probs={WAKE: 0, LIGHT: 0.1, DEEP: 0.9, REM: 0}, stirring=False, has_signal=True)
    p.evaluate(1760, deep, 10)
    d = p.evaluate(1880, deep, 600)  # data has gone stale; the predicted cycle end is now
    assert not d.fire and "deep" in d.detail


def test_light_confirmation_counts_new_minutes_only():
    p = WakePolicy(1000, 2800)
    e = StageEstimate(ts=1100, probs={WAKE: 0.1, LIGHT: 0.85, DEEP: 0.05, REM: 0}, stirring=False, has_signal=True)
    assert not p.evaluate(1160, e, 30).fire
    assert not p.evaluate(1165, e, 35).fire  # same minute re-read: still only one confirmation
    e2 = StageEstimate(ts=1160, probs=e.probs, stirring=False, has_signal=True)
    assert p.evaluate(1220, e2, 30).fire
