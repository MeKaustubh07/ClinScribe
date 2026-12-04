"""The fixed list of facets: the topics an eligibility section is expected to cover.

Used to pre-fill the labelling sheet now, and by the drafting workflow's checklist
in week 3. Order matters: the first matching rule wins, so specific facets come
before general ones.
"""

import re

FACET_RULES: list[tuple[str, str]] = [
    (
        "consent",
        r"informed consent|willing(ness)? (and able )?to (comply|participate|provide)|able to comply",
    ),
    ("pregnancy_contraception", r"pregnan|breast[- ]?feed|lactat|childbearing|contracept|nursing"),
    ("lvef", r"\bLVEF\b|ejection fraction|\bEF\b|HFrEF|HFpEF|systolic dysfunction"),
    ("nyha", r"NYHA|New York Heart"),
    ("natriuretic_peptide", r"BNP|natriuretic"),
    ("renal", r"eGFR|glomerular|creatinine|renal|kidney|dialysis"),
    ("potassium", r"potassium|hyperkal|hypokal"),
    ("blood_pressure", r"blood pressure|hypotension|hypertension|\bSBP\b|\bDBP\b"),
    (
        "heart_rhythm_device",
        r"atrial fibrillation|arrhythm|tachycardia|bradycardia|pacemaker|\bICD\b|\bCRT\b|heart rate|QTc?\b|AV block",
    ),
    (
        "recent_cv_event",
        r"myocardial infarction|acute coronary|stroke|\bTIA\b|revasculari[sz]ation|\bPCI\b|\bCABG\b|unstable angina|cardiac surgery|hospitali[sz]",
    ),
    (
        "background_therapy",
        r"ACE inhibitor|\bACEi?\b|\bARB\b|\bARNI\b|beta[- ]?blocker|diuretic|\bMRA\b|SGLT2|stable (dose|therapy|medical)|guideline[- ]directed|optimal medical|standard (therapy|treatment)",
    ),
    ("hf_diagnosis", r"heart failure|cardiomyopathy|\bCHF\b|\bHF\b"),
    (
        "valvular_structural",
        r"valv|stenosis|regurgitation|congenital|hypertrophic|amyloid|pericard|myocarditis",
    ),
    ("transplant_mcs", r"transplant|\bLVAD\b|ventricular assist|mechanical circulatory|inotrop"),
    ("hepatic", r"hepatic|liver|\bALT\b|\bAST\b|bilirubin|cirrhosis"),
    ("hematology", r"h(a)?emoglobin|an(a)?emia|platelet|bleeding|anticoagul"),
    ("diabetes_metabolic", r"diabet|HbA1c|glyc(a)?emi|\bBMI\b|body mass|obes|thyroid"),
    ("pulmonary", r"\bCOPD\b|pulmonary|asthma|oxygen"),
    ("malignancy_life_expectancy", r"malignan|cancer|life expectancy|terminal"),
    ("infection_immune", r"infection|\bHIV\b|hepatitis|immunosuppress|sepsis"),
    ("allergy_contraindication", r"hypersensitiv|allerg|contraindicat|intoleran"),
    (
        "other_trial_participation",
        r"another (clinical )?(trial|study)|investigational (drug|product|device)|participat\w+ in (any|another|other)",
    ),
    ("substance_psychiatric", r"alcohol|drug abuse|substance|psychiatric|dementia|cognitive"),
    ("age", r"\bage[ds]?\b|years (old|of age)|adults?\b"),
    ("sex", r"\bmale\b|\bfemale\b|\bmen\b|\bwomen\b"),
]
_COMPILED = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in FACET_RULES]
FACETS = [name for name, _ in FACET_RULES] + ["other"]
BOILERPLATE_FACETS = {"consent", "other_trial_participation"}


def propose_facet(text: str) -> str:
    """A first guess at a criterion's facet, for a human to confirm or correct."""
    for name, pattern in _COMPILED:
        if pattern.search(text):
            return name
    return "other"
