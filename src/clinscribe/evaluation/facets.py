"""The fixed list of facets: the topics an eligibility section is expected to cover.

Used to pre-fill the labelling sheet, and by the drafting workflow's checklist in
week 3. Order matters: the first matching rule wins, so specific facets come before
general ones. The comments say why a rule sits where it does; each reason comes from
a mistake found when the first ten trials were labelled by hand.
"""

import re

FACET_RULES: list[tuple[str, str]] = [
    # An age written out in full is unambiguous, so it is caught before anything else:
    # "must be >= 40 years old at the time of signing the informed consent" is about age.
    ("age", r"\d+\s*years?\s+(old|of age)|^\W*[<>≥≤]=?\s*\d+\s*years"),
    ("consent", r"consent"),
    (
        "pregnancy_contraception",
        r"pregnan|breast[- ]?feed|lactat|childbearing|child[- ]bearing|contracept|nursing|sperm",
    ),
    # Before the treatment and organ topics: "contraindication to metoprolol (heart rate < 45,
    # systolic blood pressure < 100)" is about the contraindication, not the blood pressure.
    (
        "allergy_contraindication",
        r"hypersensitiv|allerg|contraindicat|intoleran|sensitivity to|angioedema",
    ),
    ("lvef", r"\bLVEF\b|ejection fraction|\bEF\b|systolic dysfunction"),
    ("nyha", r"NYHA|New York Heart"),
    ("natriuretic_peptide", r"BNP|natriuretic"),
    # \brenal\b, not "renal": otherwise "adrenal insufficiency" is filed under kidneys.
    ("renal", r"eGFR|glomerular|creatinine|\brenal\b|kidney|dialysis|UACR|albuminuria"),
    ("potassium", r"potassium|hyperkal|hypokal"),
    # "portal hypertension" is a liver finding and "pulmonary hypertension" a lung one.
    (
        "blood_pressure",
        r"blood pressure|hypotension|(?<!portal )(?<!pulmonary )hypertension|\bSBP\b|\bDBP\b",
    ),
    # Before the rhythm topic: a rule about a transplant or an assist device often also
    # mentions a pacing device, and a recent admission often lists arrhythmia as one cause.
    (
        "transplant_mcs",
        r"transplant|\bLVAD\b|ventricular assist|mechanical (circulatory )?support|inotrop",
    ),
    (
        "recent_cv_event",
        r"myocardial infarction|\bMI\b|acute coronary|stroke|\bTIA\b|transient isch|revasculari[sz]ation"
        r"|\bPCI\b|percutaneous coronary|\bCABG\b|unstable angina|cardiac surgery|hospitali[sz]",
    ),
    (
        "heart_rhythm_device",
        r"atrial fibrillation|arrhythm|dysrhythm|tachycardia|bradycardia|pacemaker|\bICD\b|\bCRT\b"
        r"|cardioverter|defibrillator|sinus rhythm|heart rate|\bQT\w*|AV[- ]?block",
    ),
    (
        "background_therapy",
        r"ACE inhibitor|\bACEi?s?\b|\bARBs?\b|\bARNI\b|beta[- ]?blocker|diuretic|\bMRA\b|SGLT2|vasodilator"
        r"|sacubitril|stable (dose|therapy|medical)|guideline[- ]directed|optimal medical"
        r"|standard (therapy|treatment)",
    ),
    # Before the diagnosis topic, which would otherwise claim anything containing
    # "cardiomyopathy" or "heart failure".
    (
        "malignancy_life_expectancy",
        r"malignan|cancer|life expectancy|terminal|likely to cause death|limiting survival",
    ),
    (
        "valvular_structural",
        r"valv|stenosis|regurgitation|congenital|hypertrophic|restrictive|infiltrative|constrict"
        r"|obstructive cardiomyopathy|amyloid|pericard|myocarditis",
    ),
    (
        "hf_diagnosis",
        r"heart failure|cardiomyopathy|\bCHF\b|\bHF\b|HFrEF|HFpEF|diastolic dysfunction|decompensat"
        r"|filling pressure|alternative (probable )?(cause|diagnos)",
    ),
    ("hepatic", r"hepatic|liver|\bALT\b|\bAST\b|bilirubin|cirrhosis"),
    (
        "hematology",
        r"h(a)?emoglobin|an(a)?emia|platelet|bleeding|anticoagul|neutropenia|thrombocytopenia",
    ),
    ("diabetes_metabolic", r"diabet|\bT[12]DM\b|HbA1c|glyc(a)?emi|\bBMI\b|body mass|obes|thyroid"),
    ("pulmonary", r"\bCOPD\b|pulmonary|asthma|oxygen"),
    (
        "infection_immune",
        r"infection|\bHIV\b|hepatitis|immunosuppress|sepsis|herpes|COVID|inflammatory disorder",
    ),
    (
        "other_trial_participation",
        r"another (clinical )?(trial|study)|other (therapeutic |clinical )?(trial|study)"
        r"|participat\w+ in (any|another|other)|previous study with",
    ),
    ("substance_psychiatric", r"alcohol|drug abuse|substance|psychiatric|dementia|cognitive"),
    ("age", r"\bage[ds]?\b|years (old|of age)|adults?\b"),
    ("sex", r"\bmale\b|\bfemale\b|\bmen\b|\bwomen\b"),
]
_COMPILED = [(name, re.compile(pattern, re.IGNORECASE)) for name, pattern in FACET_RULES]
FACETS = list(dict.fromkeys(name for name, _ in FACET_RULES)) + ["other"]
BOILERPLATE_FACETS = {"consent", "other_trial_participation"}


def propose_facet(text: str) -> str:
    """A first guess at a criterion's facet, for a human to confirm or correct."""
    for name, pattern in _COMPILED:
        if pattern.search(text):
            return name
    return "other"
