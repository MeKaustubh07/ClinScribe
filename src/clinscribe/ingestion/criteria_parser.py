"""Split a registry eligibility text into individual criteria ("passages").

The registry field is one block of lightly marked-up text:

    Inclusion Criteria:

    * Age >= 18 years
    * LVEF \\<= 40% and one of:

      * NYHA class II-IV
      * ...

    Exclusion Criteria:
    ...

This parser is rule-based on purpose. The same input always gives the same
passages with the same IDs, which citations and the gold set depend on.

Every passage records `char_start`/`char_end`, offsets into the ORIGINAL text, so
a citation can be shown highlighted in its context.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

Kind = Literal["inclusion", "exclusion"]

# "\>" "\<" "\*" ... : the registry escapes markdown characters.
_ESCAPE = re.compile(r"\\([<>*_\[\]~#\-+.!()&=|`^])")

# A line that is only a heading, e.g. "Key Inclusion Criteria:", "EXCLUSION", "Exclusion criteria (any of):"
_HEADING = re.compile(
    r"""^\W*
        (?:(?:key|main|major|principal|general|primary|selected|additional|other|study|patient|subject)\s+)*
        (?P<kind>inclusion|exclusion)
        (?:\s+criteri(?:a|on))?
        (?:\s+(?:include|are|were|for\s+[\w\s-]{1,40}))?
        \s*(?:\([^)]{0,60}\))?
        \s*[:\-–.]?\s*
        (?P<rest>.*)$""",
    re.IGNORECASE | re.VERBOSE,
)

# "* text", "- text", "• text", "1. text", "1) text", "(1) text", "a) text"
_BULLET = re.compile(
    r"^(?P<indent>\s*)(?P<mark>[*\-•·]|\(?\d{1,2}[.)]|\(?[a-zA-Z][.)])\s+(?P<text>\S.*)$"
)

_SENTENCE_END = re.compile(r"(?<=[.;])\s+(?=[A-Z(])")

# Old records are sometimes flattened onto one line:
#   "Inclusion Criteria: - A - B Exclusion Criteria: - C"
_MIDLINE_HEADING = re.compile(
    r"(?<=\S)\s+(?=(?:key\s+|main\s+|major\s+)?(?:inclusion|exclusion)\s+criteria\s*:)",
    re.IGNORECASE,
)
_INLINE_DASH = re.compile(r"(?:^|\s)-\s+(?=\S)")


@dataclass
class ParsedPassage:
    kind: Kind
    ordinal: int  # 1-based position within its kind, in document order
    text: str
    char_start: int
    char_end: int
    parent_ordinal: int | None = None
    low_confidence: bool = False

    def passage_id(self, nct_id: str) -> str:
        return f"{nct_id}:{'inc' if self.kind == 'inclusion' else 'exc'}:{self.ordinal}"

    def parent_id(self, nct_id: str) -> str | None:
        if self.parent_ordinal is None:
            return None
        return f"{nct_id}:{'inc' if self.kind == 'inclusion' else 'exc'}:{self.parent_ordinal}"


@dataclass
class ParsedCriteria:
    passages: list[ParsedPassage] = field(default_factory=list)
    has_inclusion_heading: bool = False
    has_exclusion_heading: bool = False
    used_fallback: bool = False  # true if any part had to be split by sentence

    def of_kind(self, kind: Kind) -> list[ParsedPassage]:
        return [p for p in self.passages if p.kind == kind]


def unescape(text: str) -> str:
    """Undo the registry's markdown escapes: '\\>' becomes '>'."""
    return _ESCAPE.sub(r"\1", text)


def _clean(text: str) -> str:
    return " ".join(unescape(text).split())


def _match_heading(line: str) -> tuple[Kind, str] | None:
    """If the line is a section heading, return its kind and any text after it."""
    stripped = line.strip()
    if not stripped or len(stripped) > 200:
        return None
    match = _HEADING.match(stripped)
    if not match:
        return None
    rest = match.group("rest").strip()
    # "Exclusion of pregnancy by test" is a criterion, not a heading: a real heading
    # is short, or says "criteria", or ends with a colon.
    head = stripped[: len(stripped) - len(rest)] if rest else stripped
    looks_like_heading = (
        "criteri" in head.lower() or head.rstrip().endswith(":") or (not rest and len(head) < 25)
    )
    if not looks_like_heading:
        return None
    kind: Kind = "inclusion" if match.group("kind").lower() == "inclusion" else "exclusion"
    return kind, rest


@dataclass
class _Item:
    kind: Kind
    indent: int
    start: int
    end: int
    parts: list[str]
    is_bullet: bool
    low_confidence: bool = False


def parse_criteria(raw: str) -> ParsedCriteria:
    result = ParsedCriteria()
    items: list[_Item] = []
    kind: Kind = "inclusion"  # text before any heading is treated as inclusion
    current: _Item | None = None
    blank_since_last = True

    for line_start, content in _segments(raw):
        if not content.strip():
            blank_since_last = True
            continue
        content_end = line_start + len(content)

        heading = _match_heading(_strip_bullet(content))
        if heading:
            kind, rest = heading
            if kind == "inclusion":
                result.has_inclusion_heading = True
            else:
                result.has_exclusion_heading = True
            current = None
            blank_since_last = True
            if rest:
                rest_start = line_start + content.rfind(rest)
                pieces = _inline_items(rest, rest_start)
                for start, end, text in pieces:
                    current = _Item(kind, 0, start, end, [text], is_bullet=len(pieces) > 1)
                    items.append(current)
                blank_since_last = False
            continue

        bullet = _BULLET.match(content)
        if bullet:
            indent = len(bullet.group("indent").expandtabs(4))
            current = _Item(
                kind, indent, line_start + bullet.start("text"), content_end,
                [bullet.group("text")], is_bullet=True,
            )  # fmt: skip
            items.append(current)
        elif current is not None and not blank_since_last:
            # a wrapped line continuing the previous criterion
            current.parts.append(content.strip())
            current.end = content_end
        else:
            # a paragraph that is not a bullet, e.g. "For women of childbearing potential:"
            indent = len(content) - len(content.lstrip())
            start = line_start + indent
            current = _Item(kind, indent, start, content_end, [content.strip()], is_bullet=False)
            items.append(current)
        blank_since_last = False

    items = _split_unbulleted_sections(items, result)
    _number_and_nest(items, result)

    if not result.has_inclusion_heading and any(p.kind == "inclusion" for p in result.passages):
        # we assumed "inclusion" for text that had no heading saying so
        for passage in result.passages:
            if passage.kind == "inclusion":
                passage.low_confidence = True
    return result


def _segments(raw: str) -> list[tuple[int, str]]:
    """Lines of the text with their start offsets, also split where a heading starts mid-line."""
    out: list[tuple[int, str]] = []
    offset = 0
    for line in raw.splitlines(keepends=True):
        line_start, offset = offset, offset + len(line)
        content = line.rstrip("\r\n")
        position = 0
        for gap in _MIDLINE_HEADING.finditer(content):
            if (
                gap.start() - position < 15
            ):  # "Key Inclusion Criteria:" is one heading, not two parts
                continue
            out.append((line_start + position, content[position : gap.start()]))
            position = gap.end()
        out.append((line_start + position, content[position:]))
    return out


def _inline_items(rest: str, rest_start: int) -> list[tuple[int, int, str]]:
    """Text after a heading on the same line. "- A - B - C" becomes three items."""
    marks = list(_INLINE_DASH.finditer(rest))
    if len(marks) < 2 or marks[0].start() != 0:
        return [(rest_start, rest_start + len(rest), rest)]
    pieces = []
    for index, mark in enumerate(marks):
        end = marks[index + 1].start() if index + 1 < len(marks) else len(rest)
        text = rest[mark.end() : end].strip()
        if text:
            pieces.append((rest_start + mark.end(), rest_start + end, text))
    return pieces


def _strip_bullet(content: str) -> str:
    bullet = _BULLET.match(content)
    return bullet.group("text") if bullet else content


def _split_unbulleted_sections(items: list[_Item], result: ParsedCriteria) -> list[_Item]:
    """Fallback: a section written as prose (no bullets at all) is split by sentence."""
    out: list[_Item] = []
    for kind in ("inclusion", "exclusion"):
        section = [item for item in items if item.kind == kind]
        if section and not any(item.is_bullet for item in section):
            for item in section:
                text = " ".join(item.parts)
                sentences = [s for s in _SENTENCE_END.split(text) if s.strip()]
                if len(sentences) <= 1:
                    out.append(item)
                    continue
                result.used_fallback = True
                for sentence in sentences:
                    out.append(
                        _Item(item.kind, 0, item.start, item.end, [sentence],
                              is_bullet=False, low_confidence=True)
                    )  # fmt: skip
        else:
            out.extend(section)
    out.sort(key=lambda item: item.start)
    return out


def _number_and_nest(items: list[_Item], result: ParsedCriteria) -> None:
    counters = {"inclusion": 0, "exclusion": 0}
    # stack of (indent, ordinal) for the chain of open parents, per kind
    stacks: dict[str, list[tuple[int, int]]] = {"inclusion": [], "exclusion": []}
    for item in items:
        text = _clean(" ".join(item.parts))
        if len(text) < 3:
            continue
        counters[item.kind] += 1
        ordinal = counters[item.kind]
        stack = stacks[item.kind]
        while stack and stack[-1][0] >= item.indent:
            stack.pop()
        parent = stack[-1][1] if stack and item.is_bullet else None
        if not item.is_bullet:
            stack.clear()
        stack.append((item.indent, ordinal))
        result.passages.append(
            ParsedPassage(
                kind=item.kind, ordinal=ordinal, text=text, char_start=item.start,
                char_end=item.end, parent_ordinal=parent, low_confidence=item.low_confidence,
            )
        )  # fmt: skip
