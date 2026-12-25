"""The quality gate is open now, and closes when the system is made worse."""

import pytest

from clinscribe.evaluation import quality
from clinscribe.verification.checks import CheckResult


@pytest.fixture(scope="module")
def today():
    return quality.measure()


@pytest.mark.req("R-052")
def test_nothing_measured_is_worse_than_what_was_accepted(today):
    # This is the gate itself: CI runs the tests, so a drop stops the build.
    assert quality.compare(today, quality.fingerprints(), quality.load()) == []


@pytest.mark.req("R-052")
def test_a_blind_fact_check_closes_the_gate(monkeypatch):
    monkeypatch.setattr(
        "clinscribe.evaluation.perturb.check_facts", lambda *_: CheckResult("facts", "pass")
    )
    problems = quality.compare(quality.measure(), quality.fingerprints(), quality.load())
    assert any(p.startswith("caught_wrong_operator") for p in problems)


@pytest.mark.req("R-052")
def test_an_overeager_check_closes_the_gate(monkeypatch):
    monkeypatch.setattr(
        "clinscribe.evaluation.perturb.check_facts", lambda *_: CheckResult("facts", "fail")
    )
    problems = " ".join(quality.compare(quality.measure(), quality.fingerprints(), quality.load()))
    assert "false_alarms" in problems and "good_claims_removed" in problems


@pytest.mark.req("R-052")
def test_an_extractor_that_reads_less_closes_the_gate(monkeypatch):
    read = quality.extract_facts
    monkeypatch.setattr(
        quality, "extract_facts", lambda text: [f for f in read(text) if f.variable != "nyha"]
    )
    problems = " ".join(quality.compare(quality.measure(), quality.fingerprints(), quality.load()))
    assert "criteria_with_a_threshold_read" in problems


@pytest.mark.req("R-052")
def test_a_changed_prompt_closes_the_gate_until_it_is_measured(today):
    changed = {**quality.fingerprints(), "second_model": "0" * 64}
    (problem,) = quality.compare(today, changed, quality.load())
    assert "second_model prompt changed" in problem


@pytest.mark.req("R-052")
def test_better_is_fine_and_a_smaller_sample_is_not(today):
    accepted = quality.load()
    better = {**today, "topic_right": {"count": 200, "of": 210}}
    assert quality.compare(better, quality.fingerprints(), accepted) == []
    # dropping the hard cases must not look like an improvement
    fewer = {**today, "topic_right": {"count": 156, "of": 156}}
    assert "not comparable" in quality.compare(fewer, quality.fingerprints(), accepted)[0]
    missing = {k: v for k, v in today.items() if k != "topic_right"}
    assert "no longer measured" in quality.compare(missing, quality.fingerprints(), accepted)[0]
