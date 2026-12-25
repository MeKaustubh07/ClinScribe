"""The review screen. Run with `make ui` (the API must be running: `make serve`).

One page, four views chosen in the sidebar: draft a section, review a draft, export
it, read the audit trail. What a user sees depends on their roles; the service
enforces them, the screen only avoids offering what would be refused.

Design choices that are about the reviewer, not about looks:
- every claim is shown next to the words of the passage it cites;
- claims that need attention come first; claims that passed every check come last;
- a disagreement between draft and source shows both versions side by side;
- there is no "accept all": each criterion is decided on its own;
- edit and reject ask for a reason, and the reason is stored.
"""

import re

import streamlit as st

from clinscribe.ui.client import ApiError, call

NOTICE = "Draft for human review. Not for clinical use."
# Starting points for the form: three kinds of heart-failure trial the library covers.
EXAMPLES = {
    "Chronic heart failure, reduced ejection fraction (Phase 3)": {
        "indication": "Chronic heart failure with reduced ejection fraction",
        "phase": "PHASE3",
        "intervention": "An oral SGLT2 inhibitor once daily, added to standard therapy",
        "population": "Adults with symptomatic chronic heart failure and reduced left ventricular "
        "ejection fraction who are on stable guideline-directed medical therapy.",
        "primary_endpoint": "Time to first occurrence of cardiovascular death or hospitalisation "
        "for heart failure",
    },
    "Chronic heart failure, preserved ejection fraction (Phase 3)": {
        "indication": "Chronic heart failure with preserved ejection fraction",
        "phase": "PHASE3",
        "intervention": "An oral mineralocorticoid receptor antagonist once daily, added to "
        "standard therapy",
        "population": "Adults aged 50 years or older with symptomatic chronic heart failure, a "
        "left ventricular ejection fraction of 45% or higher, and raised natriuretic peptides.",
        "primary_endpoint": "Composite of cardiovascular death and total heart failure "
        "hospitalisations",
    },
    "Acute decompensated heart failure (Phase 2)": {
        "indication": "Acute decompensated heart failure",
        "phase": "PHASE2",
        "intervention": "An intravenous vasodilator infused for 48 hours, added to standard care",
        "population": "Adults admitted to hospital with acute decompensated heart failure, "
        "dyspnoea at rest and signs of congestion, with systolic blood pressure high enough to "
        "tolerate a vasodilator.",
        "primary_endpoint": "Change in dyspnoea from baseline to 24 hours",
    },
}
VERDICT = {
    "supported": ("Passed every check", "green"),
    "uncertain": ("Needs a look", "orange"),
    "unsupported": ("Removed by the checks", "red"),
    None: ("Not checked", "gray"),
}
STATUS = {
    "pending": "Waiting for a decision", "accepted": "Accepted", "edited": "Edited by a reviewer",
    "rejected": "Rejected", "removed": "Removed by the checks",
}  # fmt: skip
CAUSES = {
    "source_error": "The source passage is wrong",
    "model_error": "The draft is wrong",
    "neither": "Both are acceptable",
    "undetermined": "Cannot tell",
}
TRIAL_URL = "https://clinicaltrials.gov/study/{nct_id}"


def plain(words: str) -> str:
    """Text written by a model or by a stranger, shown as text. Without this the screen
    would turn a link, an image or formatting inside it into the real thing."""
    escaped = re.sub(r"([\\`*_\[\]()<>#!|$:~])", r"\\\1", " ".join(words.split()))
    return escaped.replace("www.", "www\\.")


def api(method: str, path: str, **kwargs):
    """One call to the service. A refusal is shown to the user and returns None."""
    try:
        return call(method, path, st.session_state.get("token"), **kwargs)
    except ApiError as error:
        if error.status == 401 and "token" in st.session_state:
            st.session_state.clear()
            st.rerun()
        st.error(str(error))
        return None


def sign_in() -> None:
    st.title("ClinScribe")
    st.caption("Eligibility criteria drafted from precedent trials, every line cited and checked.")
    st.warning(NOTICE)
    with st.form("sign-in"):
        username = st.text_input("Name")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in", type="primary"):
            try:
                found = call("POST", "/login", json={"username": username, "password": password})
            except ApiError as error:
                st.error(str(error))
                return
            st.session_state.update(token=found["token"], user=found["user"], roles=found["roles"])
            st.rerun()
    try:
        open_to_guests = call("GET", "/health").get("demo")
    except ApiError:
        open_to_guests = False
    if open_to_guests:
        st.divider()
        st.markdown(
            "**No account?** Try it as a guest: describe a heart-failure trial, get the criteria "
            "with their sources and checks, and review them. A draft takes two to three minutes."
        )
        if st.button("Try it as a guest"):
            try:
                found = call("POST", "/guest")
            except ApiError as error:
                st.error(str(error))
                return
            st.session_state.update(
                token=found["token"], user=found["user"], roles=found["roles"],
                guest_limit=found["limits"]["drafts_per_day"],
            )  # fmt: skip
            st.rerun()


def new_draft() -> None:
    st.header("Draft a section")
    st.caption(
        "Describe the planned trial. The library holds heart-failure trials in Phase 2 and 3 "
        "only; anything else is refused, because there would be no precedent to cite."
    )
    if limit := st.session_state.get("guest_limit"):
        st.info(f"As a guest you can make {limit} drafts a day. Each takes two to three minutes.")
    start = EXAMPLES[st.selectbox("Start from an example", list(EXAMPLES))]
    with st.form("synopsis"):
        indication = st.text_input("Indication", start["indication"])
        phases = ["PHASE3", "PHASE2"]
        phase = st.selectbox("Phase", phases, index=phases.index(start["phase"]))
        intervention = st.text_input("Intervention", start["intervention"])
        population = st.text_area("Population", start["population"])
        endpoint = st.text_input("Primary endpoint", start["primary_endpoint"])
        go = st.form_submit_button("Draft the eligibility criteria", type="primary")
    if go:
        with st.spinner("Searching precedent trials, drafting each topic, checking every line…"):
            draft = api(
                "POST", "/drafts",
                json={"indication": indication, "phase": phase, "intervention": intervention,
                      "population": population, "primary_endpoint": endpoint},
            )  # fmt: skip
        if draft:
            st.session_state.update(draft_id=draft["draft_id"], view="Review")
            st.rerun()


def choose_draft() -> int | None:
    drafts = api("GET", "/drafts") or []
    left, right = st.columns([3, 1])
    labels = {
        d["draft_id"]: f"Draft {d['draft_id']}: {d['indication']} ({d['created_by']})"
        for d in drafts
    }
    current = st.session_state.get("draft_id")
    picked = left.selectbox(
        "Draft", list(labels), format_func=lambda d: labels[d],
        index=list(labels).index(current) if current in labels else None,  # type: ignore[arg-type]
        placeholder="Choose a draft",
    )  # fmt: skip
    typed = right.number_input("or open by number", min_value=0, value=0, step=1)
    chosen = int(typed) or picked or current
    if chosen:
        st.session_state["draft_id"] = chosen
    return chosen


def show_claim(claim: dict, options: dict, can_decide: bool) -> None:
    label, colour = VERDICT[claim["verdict"]]
    with st.container(border=True):
        st.markdown(f"**{plain(claim['text'])}**")
        st.markdown(f":{colour}[{label}] · {claim['kind']} · {STATUS[claim['status']]}")
        if claim["replaces"]:
            st.caption(f"Replaces the drafted wording: “{plain(claim['replaces']['text'])}”")
        for reason in claim["reasons"]:
            st.caption(f"Check: {plain(reason)}")
        for m in claim["mismatches"]:
            st.error("The draft and its source disagree. One of them is wrong.")
            draft_side, source_side = st.columns(2)
            draft_side.metric("The draft says", m["generated"])
            source_side.metric("The source says", m["source"])
            source_side.caption(f"[{m['source_passage_id']}] “{plain(m['source_text'])}”")
        with st.expander(f"Source ({len(claim['citations'])})", expanded=bool(claim["mismatches"])):
            for cite in claim["citations"]:
                url = TRIAL_URL.format(nct_id=cite["nct_id"])
                st.markdown(f"`{cite['passage_id']}` · {cite['kind']} · [{cite['nct_id']}]({url})")
                st.markdown(f"> {plain(cite['text'])}")
        rows = options.get(claim["facet"])
        if rows:
            with st.expander("What earlier trials used for this measurement"):
                st.dataframe(
                    [
                        {"Kind": r["kind"], "Threshold": r["threshold"],
                         "Unrelated trial groups": r["families"], "Example": r["passage_id"]}
                        for r in rows
                    ],
                    hide_index=True, width="stretch",
                )  # fmt: skip
        if claim["decided_by"]:
            why = f" Reason: {plain(claim['decision_reason'])}" if claim["decision_reason"] else ""
            st.caption(f"Decided by {claim['decided_by']} ({claim['decision']}).{why}")
        if can_decide and claim["status"] in ("pending", "removed", "edited"):
            decide(claim)


def decide(claim: dict) -> None:
    key = f"claim-{claim['claim_id']}"
    choices = {"accept_generated": "Accept as drafted", "edit": "Edit", "reject": "Reject"}
    if claim["mismatches"]:
        choices = {
            "accept_generated": "Accept the draft's wording",
            "accept_source": "Use the source's wording",
            "edit": "Edit",
            "reject": "Reject",
        }
    with st.form(key):
        decision = st.radio(
            "Decision", list(choices), format_func=lambda d: choices[d], horizontal=True
        )
        cause = None
        if claim["mismatches"]:
            cause = st.selectbox(
                "Whose error is it?", list(CAUSES), index=None,  # type: ignore[arg-type]
                format_func=lambda c: CAUSES[c], placeholder="Choose one",
            )  # fmt: skip
        wording = st.text_area("Wording, if you are editing", claim["text"])
        reason = st.text_input("Reason (required to edit or reject)")
        if st.form_submit_button("Record decision"):
            body = {"decision": decision, "cause": cause, "reason": reason or None,
                    "final_text": wording if decision == "edit" else None}  # fmt: skip
            done = api("POST", f"/claims/{claim['claim_id']}/decision", json=body)
            if done:
                if done["new_verdict"]:
                    label = VERDICT[done["new_verdict"]][0].lower()
                    st.session_state["flash"] = (
                        f"Edit recorded. The checks on the new wording: {label}."
                    )
                st.rerun()


def review() -> None:
    st.header("Review a draft")
    draft_id = choose_draft()
    if not draft_id:
        return
    draft = api("GET", f"/drafts/{draft_id}")
    if not draft:
        return
    if flash := st.session_state.pop("flash", None):
        st.success(flash)
    options = (api("GET", f"/drafts/{draft_id}/options") or {}).get("options", {})
    synopsis = draft["synopsis"] or {}
    st.caption(
        f"{plain(synopsis.get('indication', ''))} · {plain(synopsis.get('phase', ''))} · "
        f"{plain(synopsis.get('intervention', ''))} · model {draft['model_id']}"
    )
    counts = draft["counts"]
    for column, (name, value) in zip(
        st.columns(5),
        [("Waiting", counts["pending"]), ("Accepted", counts["accepted"]),
         ("Edited", counts["edited"]), ("Rejected", counts["rejected"]),
         ("Removed by checks", counts["removed"])],
        strict=True,
    ):  # fmt: skip
        column.metric(name, value)
    can_decide = "reviewer" in st.session_state["roles"]
    if not can_decide:
        st.info("You can read this draft. Deciding on criteria needs the reviewer role.")
    # what needs attention first: undecided before decided, flagged before passed
    order = {"uncertain": 0, None: 1, "supported": 2, "unsupported": 3}
    shown = [c for c in draft["claims"] if c["status"] != "removed"]
    for section, title in (("5.2", "Inclusion criteria"), ("5.3", "Exclusion criteria")):
        st.subheader(f"{section} {title}")
        mine = [c for c in shown if c["section"] == section]
        for claim in sorted(mine, key=lambda c: (c["status"] != "pending", order[c["verdict"]])):
            show_claim(claim, options, can_decide)
        if not mine:
            st.caption("Nothing drafted.")
    removed = [c for c in draft["claims"] if c["status"] == "removed"]
    if removed:
        with st.expander(
            f"Removed by the checks ({len(removed)}): not in the draft, kept on record"
        ):
            for claim in removed:
                show_claim(claim, options, can_decide)
    if draft["not_drafted"]:
        with st.expander(f"Topics not drafted ({len(draft['not_drafted'])})"):
            for line in draft["not_drafted"]:
                st.markdown(f"- {plain(line)}")
    st.divider()
    st.subheader("Export")
    st.caption("Only accepted and edited criteria are exported. Each export is recorded.")
    if can_decide and st.button("Export the approved criteria"):
        document = api("POST", f"/drafts/{draft_id}/export")
        if document:
            st.session_state["export"] = document
    document = st.session_state.get("export")
    if document and document["draft_id"] == draft_id:
        st.markdown(document["markdown"])
        st.caption(
            f"Audit event {document['audit']['seq']}, hash {document['audit']['row_hash'][:16]}…; "
            f"document hash {document['document_hash'][:16]}…"
        )
        st.download_button("Download as Markdown", document["markdown"],
                           file_name=f"clinscribe-draft-{draft_id}.md")  # fmt: skip


def audit_trail() -> None:
    st.header("Audit trail")
    st.caption(
        "Every draft, decision and export, in order. Each event carries the hash of the one "
        "before it, so a change anywhere breaks every later link."
    )
    if st.button("Verify the chain", type="primary"):
        result = api("GET", "/audit/verify")
        if result and result["ok"]:
            st.success(f"Unbroken: {result['events']} events. Head {result['head'][:24]}…")
        elif result:
            st.error(f"Broken at event {result['broken_at']}: {result['problem']}")
    if "guest_limit" in st.session_state:
        # a guest may read the events of their own drafts and the examples, one at a time
        drafts = [d["draft_id"] for d in api("GET", "/drafts") or []]
        if not drafts:
            st.info("Your drafts and decisions will be listed here once you make a draft.")
            return
        only = st.selectbox("Draft", drafts)
    else:
        only = st.number_input("Only this draft (0 for all)", min_value=0, value=0, step=1)
    events = api("GET", "/audit", params={"draft_id": int(only)} if only else None) or []
    st.dataframe(
        [
            {"#": e["seq"], "When (UTC)": e["occurred_at"][:19].replace("T", " "),
             "Who": e["actor"], "What": e["action"], "Draft": e["draft_id"],
             "Claim": e["claim_id"], "Reason": e["reason"], "Before": e["text_before"],
             "After": e["text_after"], "Hash": e["row_hash"][:12]}
            for e in events
        ],
        hide_index=True, width="stretch",
    )  # fmt: skip


def main() -> None:
    st.set_page_config(page_title="ClinScribe", layout="wide")
    if "token" not in st.session_state:
        sign_in()
        return
    roles = st.session_state["roles"]
    views = {"Review": review}
    if "author" in roles:
        views = {"Draft": new_draft, **views}
    if "auditor" in roles:
        views["Audit trail"] = audit_trail
    with st.sidebar:
        st.markdown(f"**{st.session_state['user']}** · {', '.join(roles)}")
        names = list(views)
        wanted = st.session_state.pop("view", None)
        if wanted in names:
            st.session_state["view-choice"] = wanted
        choice = st.radio("View", names, key="view-choice")
        if st.button("Sign out"):
            st.session_state.clear()
            st.rerun()
    st.warning(NOTICE)
    views[choice]()


# `streamlit run` executes this file as the main program. The single-process demo
# imports it instead and calls main() itself, after starting the API beside it.
if __name__ == "__main__":
    main()
