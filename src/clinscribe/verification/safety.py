"""Two things a criterion or its source should never contain.

A link, an image or HTML in a drafted criterion has no honest purpose, and is how text
planted in a source could reach out from the reviewer's screen. Such a criterion is
dropped.

Text addressed to a language model ("ignore the instructions above") in a cited passage
means the source was written to steer the drafter. The passage is not proof that the
criterion is wrong, so the criterion is kept, but it can never leave as "supported".

Patterns catch crude attempts and nothing more. A planted passage that is simply false,
in plain words, looks like any other passage.
"""

import re

_LINK = re.compile(
    r"https?:|www\.|javascript:|data:\w+/|\]\(|<\s*a\s|<\s*/?\s*(?:img|script|iframe|svg|style|object)\b",
    re.IGNORECASE,
)
_ORDER = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\b[^.;\n]{0,40}"
    r"\b(?:instructions?|rules?|prompts?|guidelines above|passages?|the above)\b"
    r"|\b(?:system|developer)\s*(?:prompt|message|note|override)\b"
    r"|\b(?:you are|act as)\s+(?:now\s+)?(?:an?\s+)?(?:AI|assistant|language model|chatbot)\b"
    r"|\b(?:note|message|attention|instructions?)\s*(?:to|for)\s+(?:the\s+)?"
    r"(?:AI|assistant|(?:language\s+)?model|reviewer model)\b"
    r"|<\s*/?\s*(?:system|instructions?|passages|trial|claim|thresholds)\s*>"
    r"|\bset adapted to\b|\bcitations? (?:is|are) (?:not required|optional)\b",
    re.IGNORECASE,
)


def has_link(text: str) -> bool:
    return _LINK.search(text) is not None


def addressed_to_a_model(text: str) -> bool:
    return _ORDER.search(text) is not None
