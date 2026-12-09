"""What an eligibility section for a heart-failure trial is expected to cover.

A fixed list, in the order the section is written. Fixed on purpose: a list that
the model invented each time could not be tested for completeness.

Each entry is (facet, title shown in refusals, search phrase). The search phrase is
what a person would type to find precedents for that topic. `core` marks the topics
nearly every heart-failure trial has; the rest are common but optional, and a missing
optional topic is reported without counting toward refusing the whole draft.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FacetPlan:
    facet: str
    title: str
    query: str
    core: bool = False


CHECKLIST: tuple[FacetPlan, ...] = (
    FacetPlan("age", "Age", "age years adults", core=True),
    FacetPlan("consent", "Informed consent", "written informed consent", core=True),
    FacetPlan("hf_diagnosis", "Heart failure diagnosis",
              "diagnosis of chronic heart failure duration symptoms", core=True),
    FacetPlan("lvef", "Ejection fraction",
              "left ventricular ejection fraction LVEF", core=True),
    FacetPlan("nyha", "Functional class",
              "NYHA New York Heart Association functional class", core=True),
    FacetPlan("natriuretic_peptide", "Natriuretic peptides",
              "NT-proBNP BNP natriuretic peptide level"),
    FacetPlan("background_therapy", "Background therapy",
              "stable guideline-directed medical therapy ACE inhibitor beta-blocker", core=True),
    FacetPlan("renal", "Renal function",
              "renal function eGFR estimated glomerular filtration rate creatinine", core=True),
    FacetPlan("potassium", "Potassium", "serum potassium hyperkalemia"),
    FacetPlan("blood_pressure", "Blood pressure",
              "systolic blood pressure hypotension uncontrolled hypertension"),
    FacetPlan("heart_rhythm_device", "Heart rhythm and devices",
              "atrial fibrillation arrhythmia heart rate pacemaker ICD CRT implantation"),
    FacetPlan("recent_cv_event", "Recent cardiovascular events",
              "recent myocardial infarction stroke revascularization acute coronary syndrome",
              core=True),
    FacetPlan("valvular_structural", "Valvular and structural heart disease",
              "valvular heart disease hypertrophic cardiomyopathy amyloidosis myocarditis"),
    FacetPlan("transplant_mcs", "Transplant and mechanical support",
              "heart transplant ventricular assist device inotropes"),
    FacetPlan("hepatic", "Hepatic function", "hepatic impairment liver disease ALT AST bilirubin"),
    FacetPlan("hematology", "Haematology", "hemoglobin anemia bleeding"),
    FacetPlan("diabetes_metabolic", "Diabetes and metabolic",
              "diabetes HbA1c body mass index"),
    FacetPlan("pulmonary", "Pulmonary disease", "severe pulmonary disease COPD oxygen"),
    FacetPlan("malignancy_life_expectancy", "Malignancy and life expectancy",
              "malignancy cancer life expectancy", core=True),
    FacetPlan("infection_immune", "Infection", "active infection HIV hepatitis"),
    FacetPlan("allergy_contraindication", "Hypersensitivity and contraindications",
              "hypersensitivity allergy contraindication to study drug", core=True),
    FacetPlan("pregnancy_contraception", "Pregnancy and contraception",
              "pregnant breastfeeding women of childbearing potential contraception", core=True),
    FacetPlan("other_trial_participation", "Other trial participation",
              "participation in another clinical trial investigational drug", core=True),
    FacetPlan("substance_psychiatric", "Substance use and psychiatric conditions",
              "alcohol or drug abuse psychiatric condition compliance"),
)  # fmt: skip
