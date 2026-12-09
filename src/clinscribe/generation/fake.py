"""A stand-in drafter that needs no account: it copies the first passage it is shown.

It reads the prompt exactly as a model would, so it exercises the same path:
prompt -> structured answer -> validation -> citation check. Its drafts are not
worth reading; they are for trying the workflow and for tests.
"""

import re
from typing import Any

from pydantic import BaseModel

from clinscribe.core.llm import FakeProvider

_PASSAGE = re.compile(r"^\[(?P<id>[^\]]+)\] \((?P<kind>inclusion|exclusion); [^)]*\) (?P<text>.+)$")


def _copy_first_passage(system: str, user: str, schema: type[BaseModel]) -> dict[str, Any]:
    block = user.split("<passages>", 1)[1].split("</passages>", 1)[0]
    for line in block.splitlines():
        match = _PASSAGE.match(line.strip())
        if match and len(match["text"]) >= 5:
            return {
                "criteria": [
                    {
                        "kind": match["kind"],
                        "text": match["text"][:600],
                        "cited_passage_ids": [match["id"]],
                        "adapted": False,
                    }
                ]
            }
    return {"criteria": []}


def copying_provider() -> FakeProvider:
    return FakeProvider(_copy_first_passage)
