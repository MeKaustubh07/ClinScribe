"""The review screen, driven without a browser, talking to the real service."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from clinscribe.ui import client as ui_client
from tests.integration.test_api import PASSWORD, client, events  # noqa: F401
from tests.integration.test_drafting import retriever  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture
def screen(client, monkeypatch):  # noqa: F811
    # the screen's only door to the system is HTTP; here that door opens onto the test service
    monkeypatch.setattr(ui_client, "http", client)
    return AppTest.from_file(str(Path(ui_client.__file__).with_name("app.py")), default_timeout=30)


def press(at, label):
    next(b for b in at.button if b.label == label).click()
    return at.run()


def words(at):
    return " ".join(str(e.value) for e in [*at.markdown, *at.caption, *at.error, *at.success])


@pytest.mark.req("R-053", "R-070")
def test_sign_in_draft_decide_and_verify(screen, session_factory):
    at = screen.run()
    assert not at.exception
    assert any("Not for clinical use" in w.value for w in at.warning)
    # nothing but the sign-in form before signing in
    assert [b.label for b in at.button] == ["Sign in"]
    at.text_input[0].set_value("k.everything")
    at.text_input[1].set_value("not the password")
    at = press(at, "Sign in")
    assert "wrong name or password" in words(at)
    at.text_input[1].set_value(PASSWORD)
    at = press(at, "Sign in")
    assert not at.exception and any("Not for clinical use" in w.value for w in at.warning)

    at = press(at, "Draft the eligibility criteria")
    assert not at.exception
    shown = words(at)
    assert "**LVEF <= 40%**" in shown and "**LVEF >= 40%**" in shown
    # the claim that disagrees with its source shows both versions, and comes first
    assert "The draft and its source disagree" in shown
    assert {m.label: m.value for m in at.metric}["The draft says"] == "lvef >= 40"
    assert {m.label: m.value for m in at.metric}["The source says"] == "lvef <= 40"
    claims = [m.value for m in at.markdown if m.value.startswith("**LVEF")]
    assert claims[0] == "**LVEF >= 40%**" and claims[-1] == "**LVEF <= 40%**"
    assert {m.label: m.value for m in at.metric}["Waiting"] == "3"
    assert "Accept all" not in [b.label for b in at.button]

    # deciding without saying whose error it was is refused by the service, and said so
    record = [b for b in at.button if b.label == "Record decision"]
    assert len(record) == 3
    record[0].click()
    at = at.run()
    assert "whose error" in words(at)
    # the last claim passed every check: accept it as drafted
    [b for b in at.button if b.label == "Record decision"][-1].click()
    at = at.run()
    assert not at.exception
    counts = {m.label: m.value for m in at.metric}
    assert (counts["Waiting"], counts["Accepted"]) == ("2", "1")
    assert events(session_factory) == [
        ("DRAFT_CREATED", "k.everything"), ("CLAIM_ACCEPTED", "k.everything"),
    ]  # fmt: skip

    at = press(at, "Export the approved criteria")
    assert "1. LVEF <= 40% [NCT00000001:inc:1]" in words(at)

    at.sidebar.radio[0].set_value("Audit trail")
    at = at.run()
    at = press(at, "Verify the chain")
    assert "Unbroken: 3 events" in words(at)
