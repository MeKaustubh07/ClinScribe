import pytest

from clinscribe.ingestion.criteria_parser import parse_criteria, unescape

pytestmark = pytest.mark.req("R-005")

STANDARD = (
    "Inclusion Criteria:\n\n"
    "* Age \\>= 18 years\n"
    "* LVEF \\<= 40% and one of:\n\n"
    "  * NYHA class II-IV\n"
    "  * Hospitalisation for heart failure\n"
    "    within 12 months\n"
    "* Written informed consent\n\n"
    "Exclusion Criteria:\n\n"
    "* eGFR \\< 30 mL/min/1.73 m\\^2\n"
    "* Pregnancy\n"
)


def texts(parsed, kind):
    return [p.text for p in parsed.of_kind(kind)]


def test_unescape():
    assert unescape(r"LVEF \<= 40% \[local\]") == "LVEF <= 40% [local]"


def test_standard_layout():
    parsed = parse_criteria(STANDARD)
    assert parsed.has_inclusion_heading and parsed.has_exclusion_heading
    assert not parsed.used_fallback
    assert texts(parsed, "inclusion") == [
        "Age >= 18 years",
        "LVEF <= 40% and one of:",
        "NYHA class II-IV",
        "Hospitalisation for heart failure within 12 months",  # wrapped line rejoined
        "Written informed consent",
    ]
    assert texts(parsed, "exclusion") == ["eGFR < 30 mL/min/1.73 m^2", "Pregnancy"]
    assert not any(p.low_confidence for p in parsed.passages)


def test_ordinals_restart_per_kind_and_ids_are_readable():
    parsed = parse_criteria(STANDARD)
    assert [p.ordinal for p in parsed.of_kind("inclusion")] == [1, 2, 3, 4, 5]
    assert [p.ordinal for p in parsed.of_kind("exclusion")] == [1, 2]
    assert parsed.of_kind("exclusion")[0].passage_id("NCT01234567") == "NCT01234567:exc:1"


def test_sub_bullets_point_to_their_parent():
    parsed = parse_criteria(STANDARD)
    inclusion = parsed.of_kind("inclusion")
    assert inclusion[2].parent_ordinal == 2 and inclusion[3].parent_ordinal == 2
    assert inclusion[4].parent_ordinal is None  # back at top level
    assert inclusion[2].parent_id("NCT01234567") == "NCT01234567:inc:2"


def test_offsets_point_into_the_original_text():
    parsed = parse_criteria(STANDARD)
    for passage in parsed.passages:
        original = STANDARD[passage.char_start : passage.char_end]
        assert " ".join(unescape(original).split()) == passage.text


def test_parsing_is_deterministic():
    assert parse_criteria(STANDARD) == parse_criteria(STANDARD)


@pytest.mark.parametrize(
    "heading",
    ["Key Inclusion Criteria:", "INCLUSION CRITERIA", "Inclusion criteria -", "Main inclusion criteria:",
     "Inclusion:", "* Inclusion Criteria:", "Inclusion Criteria (all must be met):"],
)  # fmt: skip
def test_heading_spellings(heading):
    parsed = parse_criteria(
        f"{heading}\n\n* A first rule\n\nExclusion Criteria:\n\n* A second rule\n"
    )
    assert parsed.has_inclusion_heading
    assert texts(parsed, "inclusion") == ["A first rule"]
    assert texts(parsed, "exclusion") == ["A second rule"]


def test_a_criterion_that_starts_with_the_word_exclusion_is_not_a_heading():
    parsed = parse_criteria(
        "Inclusion Criteria:\n\n* Exclusion of pregnancy by a negative test before dosing\n"
    )
    assert not parsed.has_exclusion_heading
    assert texts(parsed, "inclusion") == ["Exclusion of pregnancy by a negative test before dosing"]


def test_numbered_and_dashed_lists():
    parsed = parse_criteria(
        "Inclusion Criteria:\n1. First\n2) Second\n- Third\n\nExclusion Criteria:\n(1) Fourth\na) Fifth\n"
    )
    assert texts(parsed, "inclusion") == ["First", "Second", "Third"]
    assert texts(parsed, "exclusion") == ["Fourth", "Fifth"]


def test_text_on_the_heading_line_is_kept():
    parsed = parse_criteria(
        "Inclusion Criteria: Adults with chronic heart failure\n\nExclusion Criteria:\n* X-ray\n"
    )
    assert texts(parsed, "inclusion") == ["Adults with chronic heart failure"]


def test_record_flattened_onto_one_line():
    raw = "Inclusion Criteria: - Symptomatic CHF - Reduced LVEF Exclusion Criteria: - Hypertension - Unstable angina"
    parsed = parse_criteria(raw)
    assert texts(parsed, "inclusion") == ["Symptomatic CHF", "Reduced LVEF"]
    assert texts(parsed, "exclusion") == ["Hypertension", "Unstable angina"]
    assert (
        raw[parsed.passages[1].char_start : parsed.passages[1].char_end].strip() == "Reduced LVEF"
    )


def test_prose_section_falls_back_to_sentences_and_is_flagged():
    parsed = parse_criteria(
        "Inclusion Criteria:\n\nAdults with heart failure. LVEF below 40%. On stable therapy.\n\n"
        "Exclusion Criteria:\n\n* Pregnancy\n"
    )
    assert parsed.used_fallback
    assert len(parsed.of_kind("inclusion")) == 3
    assert all(p.low_confidence for p in parsed.of_kind("inclusion"))
    assert not parsed.of_kind("exclusion")[0].low_confidence


def test_no_headings_is_treated_as_inclusion_with_low_confidence():
    parsed = parse_criteria("* Adults with heart failure\n* NYHA class III\n")
    assert not parsed.has_inclusion_heading and not parsed.has_exclusion_heading
    assert len(parsed.of_kind("inclusion")) == 2
    assert all(p.low_confidence for p in parsed.passages)


def test_intro_paragraph_between_bullets_is_its_own_passage():
    parsed = parse_criteria(
        "Inclusion Criteria:\n\n* Adults\n\nFor women of childbearing potential:\n\n* Negative pregnancy test\n"
    )
    assert texts(parsed, "inclusion") == [
        "Adults", "For women of childbearing potential:", "Negative pregnancy test",
    ]  # fmt: skip


def test_empty_and_blank_input():
    assert parse_criteria("").passages == []
    assert parse_criteria("\n\n  \n").passages == []
