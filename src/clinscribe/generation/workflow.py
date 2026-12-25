"""The drafting workflow: a fixed sequence of steps, written as a LangGraph graph.

    validate -> plan_facets -> retrieve -> draft -> screen -> verify -> assemble
        \\_ (refused) _/                     ^                  |
                                            \\__ repair (once) _/

Only `draft` and the entailment part of `verify` call a language model. Everything
else is ordinary code, so it can be tested exactly. The model has no tools: all it
can do is return criteria, and those must then get past the gate.

    screen    drops criteria that cite nothing retrieved, or repeat another
    verify    gives each remaining claim a verdict (supported/uncertain/unsupported)
    repair    for a topic left with nothing usable, one more attempt, told what failed
    assemble  numbers what survived under the template headings

Two kinds of refusal:
  * a topic with too little precedent is listed as "not drafted" instead of being
    written from weak evidence;
  * the whole draft is refused when the trial is outside the corpus, or when too
    many core topics came back empty.
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.hashing import content_hash
from clinscribe.core.llm import Budget, BudgetExceeded, LLMProvider, ModelConfig
from clinscribe.core.models import Draft, DraftClaim, RunConfig
from clinscribe.generation.checklist import CHECKLIST, FacetPlan
from clinscribe.generation.prompts import PROMPT_HASH, SYSTEM, user_prompt
from clinscribe.generation.schemas import (
    SECTIONS,
    Claim,
    DraftedCriterion,
    DraftResult,
    Evidence,
    FacetDraft,
    RejectedClaim,
    Synopsis,
)
from clinscribe.generation.thresholds import ThresholdRow, ThresholdTable
from clinscribe.retrieval.embedder import Embedder
from clinscribe.retrieval.hybrid import HybridRetriever
from clinscribe.retrieval.types import RetrievalFilters
from clinscribe.review import audit
from clinscribe.verification.checks import Cited
from clinscribe.verification.entailment import PROMPT_HASH as ENTAILMENT_PROMPT_HASH
from clinscribe.verification.gate import Verifier
from clinscribe.verification.safety import has_link

# The corpus holds heart-failure trials only. Anything else has no precedent in it.
SUPPORTED_INDICATION = re.compile(r"heart failure|cardiac failure|cardiomyopath", re.IGNORECASE)


@dataclass(frozen=True)
class WorkflowConfig:
    evidence_k: int = 8  # passages shown to the model per topic
    # A topic is drafted only if at least this many trials stand behind its passages.
    # Trials are counted, not passages: "Written informed consent" used word for word
    # by fifty trials is one passage, and is strong precedent.
    min_supporting_trials: int = 2
    # Minimum reranker score for a passage to count as evidence. The local model scores
    # on-topic passages above 0 and unrelated ones far below (-7 and lower when checked),
    # so 0 separates them. It applies only when a reranker is in use.
    score_floor: float | None = 0.0
    max_missing_core_share: float = 0.5  # refuse the draft above this share of empty core topics
    concurrency: int = 4  # model calls in flight at once
    # Two criteria whose embeddings are at least this similar say the same thing; the
    # later one is dropped. Needs an embedder; exact repeats are dropped regardless.
    duplicate_similarity: float = 0.90
    repair: bool = True  # one more attempt for a topic the gate emptied


class State(TypedDict, total=False):
    raw_synopsis: dict[str, Any]
    filters: RetrievalFilters
    synopsis: Synopsis
    plan: list[FacetPlan]
    evidence: dict[str, list[Evidence]]
    thresholds: dict[str, list[ThresholdRow]]  # topic -> thresholds in use, for the prompt
    drafted: dict[str, list[DraftedCriterion]]
    candidates: list[Claim]  # passed the screen; verdicts are added by verify
    problems: dict[str, list[str]]  # topic -> what the gate objected to (drives repair)
    repaired: bool
    refusals: list[str]  # topic-level: listed under "Not drafted"
    fatal: list[str]  # draft-level: the whole draft is refused
    claims: list[Claim]
    rejected: list[RejectedClaim]
    unsupported: list[Claim]


@dataclass
class DraftingWorkflow:
    retriever: HybridRetriever
    provider: LLMProvider
    model: ModelConfig
    config: WorkflowConfig = field(default_factory=WorkflowConfig)
    retrieval_config: dict[str, Any] = field(default_factory=dict)  # recorded, not used
    verifier: Verifier | None = None  # None = draft only, claims carry no verdict
    embedder: Embedder | None = None  # for spotting criteria that repeat each other
    checklist: tuple[FacetPlan, ...] = CHECKLIST
    # None = passages from the search only; set = numeric topics also get the table
    threshold_table: ThresholdTable | None = None

    def __post_init__(self) -> None:
        self._budget = Budget()
        graph = StateGraph(State)
        graph.add_node("validate", self._validate)
        graph.add_node("plan_facets", self._plan_facets)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("draft", self._draft)
        graph.add_node("screen", self._screen)
        graph.add_node("verify", self._verify)
        graph.add_node("repair", self._repair)
        graph.add_node("assemble", self._assemble)
        graph.add_edge(START, "validate")
        graph.add_conditional_edges(
            "validate",
            lambda state: "refused" if state.get("fatal") else "ok",
            {"refused": END, "ok": "plan_facets"},
        )
        graph.add_edge("plan_facets", "retrieve")
        graph.add_edge("retrieve", "draft")
        graph.add_edge("draft", "screen")
        graph.add_edge("screen", "verify")
        graph.add_conditional_edges(
            "verify",
            lambda state: (
                "repair" if state.get("problems") and not state.get("repaired") else "done"
            ),
            {"repair": "repair", "done": "assemble"},
        )
        graph.add_edge("repair", "screen")  # the retry goes through the same screen and gate
        graph.add_edge("assemble", END)
        self._graph = graph.compile()

    # ---- what identifies this configuration -------------------------------------

    def run_config(self) -> dict[str, Any]:
        return {
            "task": "draft",
            "prompt_hash": PROMPT_HASH,
            "model": asdict(self.model),
            "workflow": asdict(self.config),
            "verifier": None
            if self.verifier is None
            else {
                "entailment_prompt_hash": ENTAILMENT_PROMPT_HASH,
                "model": asdict(self.verifier.model) if self.verifier.model else None,
            },
            "duplicate_embedding_model": self.embedder.model if self.embedder else None,
            "checklist": content_hash([asdict(plan) for plan in self.checklist]),
            "threshold_table": self.threshold_table.describe() if self.threshold_table else None,
            "retrieval": {
                **self.retrieval_config,
                "candidates_per_leg": self.retriever.candidates,
                "rrf_k": self.retriever.rrf_k,
                "reranker": self.retriever.reranker.name if self.retriever.reranker else None,
                "rerank_pool": self.retriever.rerank_pool if self.retriever.reranker else None,
            },
        }

    # ---- the nodes ---------------------------------------------------------------

    def _validate(self, state: State) -> State:
        try:
            synopsis = Synopsis.model_validate(state["raw_synopsis"])
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'synopsis'}: {e['msg']}"
                for e in error.errors()
            )
            return {"fatal": [f"The trial description is not valid ({problems})."]}
        if not SUPPORTED_INDICATION.search(synopsis.indication):
            return {
                "fatal": [
                    f'The indication "{synopsis.indication}" is outside the reference library, '
                    "which holds heart-failure trials only. Drafting from it would mean "
                    "borrowing criteria from a different disease, so no draft was written."
                ]
            }
        return {"synopsis": synopsis}

    def _plan_facets(self, state: State) -> State:
        return {"plan": list(self.checklist)}

    def _retrieve(self, state: State) -> State:
        evidence: dict[str, list[Evidence]] = {}
        thresholds: dict[str, list[ThresholdRow]] = {}
        refusals: list[str] = []
        for plan in state["plan"]:
            # The search is for the topic alone. The trial narrows it through the filters
            # (phase, intervention type) and through the prompt, not through the query:
            # with the trial description appended, a search for "informed consent" came
            # back with ejection-fraction passages, because the description outweighed
            # the topic (measured: about 70 of 192 passages on topic, against 168).
            found = self.retriever.search(plan.query, state["filters"], k=self.config.evidence_k)
            floor = self.config.score_floor
            if floor is not None:
                found = [p for p in found if p.rerank_score is None or p.rerank_score >= floor]
            if sum(p.support_count for p in found) < self.config.min_supporting_trials:
                refusals.append(f"{plan.title}: no supported precedent found.")
                continue
            evidence[plan.facet] = [
                Evidence(
                    passage_id=p.passage_id, nct_id=p.nct_id, kind=p.kind,  # type: ignore[arg-type]
                    text=p.text, support_count=p.support_count, rerank_score=p.rerank_score,
                )
                for p in found
            ]  # fmt: skip
            if self.threshold_table is not None:
                # The thresholds in use for this topic, straight from the stored facts.
                # Each row's passage joins the evidence, so it can be cited and checked
                # like any other.
                rows = self.threshold_table.rows(plan.facet, state["filters"])
                if rows:
                    thresholds[plan.facet] = rows
                    shown = {e.passage_id for e in evidence[plan.facet]}
                    for row in rows:
                        if row.passage.passage_id not in shown:
                            shown.add(row.passage.passage_id)
                            evidence[plan.facet].append(row.passage)
        return {"evidence": evidence, "refusals": refusals, "thresholds": thresholds}

    def _draft_topics(
        self, state: State, plans: list[FacetPlan], problems: dict[str, list[str]] | None = None
    ) -> tuple[dict[str, list[DraftedCriterion]], list[str]]:
        """One model call per topic, several at once. Returns drafts and refusal lines."""
        synopsis, evidence = state["synopsis"], state["evidence"]

        def one(plan: FacetPlan) -> list[DraftedCriterion] | str:
            try:
                self._budget.check()
                prompt = user_prompt(
                    synopsis,
                    plan,
                    evidence[plan.facet],
                    (problems or {}).get(plan.facet),
                    state.get("thresholds", {}).get(plan.facet),
                )
                result = self.provider.generate(SYSTEM, prompt, FacetDraft, self.model)
            except BudgetExceeded as error:
                return f"{plan.title}: not drafted ({error})."
            except Exception as error:  # one failed topic must not lose the others
                return f"{plan.title}: drafting failed ({type(error).__name__}: {error!s:.200})."
            self._budget.add(result)
            return FacetDraft.model_validate(result.data).criteria

        with ThreadPoolExecutor(max_workers=self.config.concurrency) as pool:
            outcomes = list(pool.map(one, plans))

        drafted: dict[str, list[DraftedCriterion]] = {}
        refusals: list[str] = []
        for plan, outcome in zip(plans, outcomes, strict=True):
            if isinstance(outcome, str):
                refusals.append(outcome)
            elif not outcome:
                refusals.append(f"{plan.title}: no suitable precedent among the passages found.")
            else:
                drafted[plan.facet] = outcome
        return drafted, refusals

    def _draft(self, state: State) -> State:
        plans = [plan for plan in state["plan"] if plan.facet in state["evidence"]]
        drafted, refusals = self._draft_topics(state, plans)
        return {"drafted": drafted, "refusals": [*state.get("refusals", []), *refusals]}

    def _screen(self, state: State) -> State:
        """Citation integrity and repeats. What survives becomes a candidate claim."""
        kept: list[tuple[FacetPlan, DraftedCriterion, list[str]]] = []
        rejected = list(state.get("rejected", []))
        seen: set[str] = set()
        for plan in state["plan"]:
            shown = {e.passage_id for e in state["evidence"].get(plan.facet, [])}
            for criterion in state["drafted"].get(plan.facet, []):
                valid = [pid for pid in dict.fromkeys(criterion.cited_passage_ids) if pid in shown]
                fingerprint = " ".join(criterion.text.lower().split())
                if not valid:
                    reason = "cites no passage that was retrieved for this topic"
                elif has_link(criterion.text):
                    reason = "contains a link or HTML, which a criterion has no use for"
                elif fingerprint in seen:
                    reason = "repeats an earlier criterion"
                else:
                    seen.add(fingerprint)
                    kept.append((plan, criterion, valid))
                    continue
                item = RejectedClaim(facet=plan.facet, text=criterion.text, reason=reason)
                if item not in rejected:
                    rejected.append(item)

        repeats = self._near_duplicates([c.text for _, c, _ in kept], [c.kind for _, c, _ in kept])
        for index in sorted(repeats, reverse=True):
            plan, criterion, _ = kept.pop(index)
            rejected.append(
                RejectedClaim(
                    facet=plan.facet, text=criterion.text,
                    reason="says the same as an earlier criterion in other words",
                )
            )  # fmt: skip

        # a claim judged on the first pass keeps its verdict through a repair
        previous = {(c.facet, c.text): c for c in state.get("candidates", [])}
        candidates = [
            previous.get((plan.facet, criterion.text))
            or Claim(
                number=0, section=SECTIONS[criterion.kind], facet=plan.facet, kind=criterion.kind,
                text=criterion.text, cited_passage_ids=valid, adapted=criterion.adapted,
                adaptation_note=criterion.adaptation_note,
            )
            for plan, criterion, valid in kept
        ]  # fmt: skip
        return {"candidates": candidates, "rejected": rejected}

    def _near_duplicates(self, texts: list[str], kinds: list[str]) -> set[int]:
        """Indexes of criteria that repeat an earlier one of the same kind in other words."""
        if self.embedder is None or len(texts) < 2:
            return set()
        vectors = self.embedder.embed(texts)  # unit length, so a dot product is the cosine
        dropped: set[int] = set()
        for later in range(1, len(texts)):
            for earlier in range(later):
                if earlier in dropped or kinds[earlier] != kinds[later]:
                    continue
                similarity = sum(
                    a * b for a, b in zip(vectors[earlier], vectors[later], strict=True)
                )
                if similarity >= self.config.duplicate_similarity:
                    dropped.add(later)
                    break
        return dropped

    def _verify(self, state: State) -> State:
        """Give every candidate a verdict. Claims judged on an earlier pass keep theirs."""
        candidates = state["candidates"]
        if self.verifier is None:
            return {"candidates": candidates, "problems": {}}
        verifier = self.verifier

        def one(claim: Claim) -> Claim:
            if claim.verdict is not None:
                return claim
            available = {
                e.passage_id: Cited(e.passage_id, e.kind, e.text)
                for e in state["evidence"].get(claim.facet, [])
            }
            result = verifier.verify(
                kind=claim.kind, text=claim.text, cited_ids=claim.cited_passage_ids,
                adapted=claim.adapted, available=available, budget=self._budget,
            )  # fmt: skip
            return claim.model_copy(
                update={
                    "verdict": result.verdict, "reasons": result.reasons,
                    "entailment": result.entailment,
                    "mismatches": [dict(m) for c in result.checks for m in c.mismatches],
                    "checks": [
                        {"name": c.name, "status": c.status, "detail": c.detail}
                        for c in result.checks
                    ],
                }
            )  # fmt: skip

        with ThreadPoolExecutor(max_workers=self.config.concurrency) as pool:
            judged = list(pool.map(one, candidates))

        # A topic is worth one more attempt when it was drafted and nothing usable is left.
        problems: dict[str, list[str]] = {}
        if self.config.repair and not state.get("repaired"):
            for plan in state["plan"]:
                if plan.facet not in state["drafted"]:
                    continue
                mine = [c for c in judged if c.facet == plan.facet]
                if any(c.verdict != "unsupported" for c in mine):
                    continue
                problems[plan.facet] = [f'"{c.text}": {"; ".join(c.reasons)}' for c in mine] or [
                    "every criterion cited a passage that is not in <passages>"
                ]
        return {"candidates": judged, "problems": problems}

    def _repair(self, state: State) -> State:
        """One bounded retry: redraft only the emptied topics, saying what was wrong."""
        problems = state["problems"]
        plans = [plan for plan in state["plan"] if plan.facet in problems]
        redrafted, _ = self._draft_topics(state, plans, problems)
        # A topic with no usable retry is emptied, so the screen does not bring back the
        # first attempt. The first attempt's failed claims stay on the record.
        retried = {plan.facet: redrafted.get(plan.facet, []) for plan in plans}
        failed = [c for c in state["candidates"] if c.facet in problems]
        return {
            "drafted": {**state["drafted"], **retried},
            "candidates": [c for c in state["candidates"] if c.facet not in problems],
            "repaired": True,
            "unsupported": [*state.get("unsupported", []), *failed],
        }

    def _assemble(self, state: State) -> State:
        """Number what the gate let through, and decide whether the draft stands."""
        judged = state["candidates"]
        kept = [c for c in judged if c.verdict != "unsupported"]
        unsupported = [
            *state.get("unsupported", []),
            *(c for c in judged if c.verdict == "unsupported"),
        ]
        refusals = list(state.get("refusals", []))
        for plan in state["plan"]:
            if plan.facet in state["drafted"] and not any(c.facet == plan.facet for c in kept):
                refusals.append(f"{plan.title}: nothing drafted passed the checks.")

        claims: list[Claim] = []
        for section in SECTIONS.values():
            for claim in (c for c in kept if c.section == section):
                number = 1 + sum(c.section == section for c in claims)
                claims.append(claim.model_copy(update={"number": number}))

        core = [plan for plan in state["plan"] if plan.core]
        covered = {claim.facet for claim in claims}
        missing = [plan.title for plan in core if plan.facet not in covered]
        fatal: list[str] = []
        if core and len(missing) / len(core) > self.config.max_missing_core_share:
            fatal.append(
                f"{len(missing)} of {len(core)} core topics could not be drafted from precedent "
                f"({', '.join(missing)}). A section with this many gaps would mislead, "
                "so no draft was written."
            )
        return {"claims": claims, "unsupported": unsupported, "refusals": refusals, "fatal": fatal}

    # ---- the entry point ------------------------------------------------------------

    def run(
        self,
        synopsis: dict[str, Any] | Synopsis,
        filters: RetrievalFilters | None = None,
        *,
        max_cost_usd: float | None = None,
        save_to: sessionmaker[Session] | None = None,
        actor: str | None = None,
    ) -> DraftResult:
        """`actor` names the person who asked for the draft. When given, the saved draft
        carries the name and one DRAFT_CREATED event joins the audit trail, in the same
        transaction as the draft. Evaluation runs give none and leave no audit event."""
        raw = synopsis.model_dump() if isinstance(synopsis, Synopsis) else synopsis
        self._budget = Budget(max_cost_usd)
        begin = time.perf_counter()
        if filters is None:
            phase = raw.get("phase") if isinstance(raw, dict) else None
            filters = RetrievalFilters(
                phases=(phase,) if isinstance(phase, str) else (),
                intervention_type=raw.get("intervention_type") or None,
            )
        state: State = self._graph.invoke({"raw_synopsis": raw, "filters": filters})  # type: ignore[assignment]

        fatal = state.get("fatal", [])
        config = self.run_config()
        result = DraftResult(
            status="refused" if fatal else "drafted",
            synopsis=state.get("synopsis"),
            claims=[] if fatal else state.get("claims", []),
            refusals=fatal + state.get("refusals", []) if fatal else state.get("refusals", []),
            rejected=state.get("rejected", []),
            unsupported=state.get("unsupported", []),
            evidence=state.get("evidence", {}),
            config_hash=content_hash(config),
            cost_usd=round(self._budget.spent_usd, 6),
            input_tokens=self._budget.input_tokens,
            output_tokens=self._budget.output_tokens,
            model_calls=self._budget.calls,
            cached_calls=self._budget.cached_calls,
            latency_ms=round((time.perf_counter() - begin) * 1000, 1),
        )
        # A run in which no model call succeeded (an expired key, say) is a failed
        # attempt, not a draft. Refusals reached by the workflow itself are kept.
        attempted_nothing = self._budget.calls == 0 and any(
            "drafting failed" in refusal for refusal in result.refusals
        )
        if save_to is not None and not attempted_nothing:
            result.draft_id = _save(save_to, raw, config, result, actor)
        return result


def _save(
    session_factory: sessionmaker[Session],
    raw: dict[str, Any],
    config: dict[str, Any],
    result: DraftResult,
    actor: str | None = None,
) -> int:
    with session_factory.begin() as session:
        if session.get(RunConfig, result.config_hash) is None:
            session.add(RunConfig(config_hash=result.config_hash, config=config))
            session.flush()
        draft = Draft(
            synopsis=raw, config_hash=result.config_hash, status=result.status,
            refusals=result.refusals, rejected=[r.model_dump() for r in result.rejected],
            cost_usd=result.cost_usd, input_tokens=result.input_tokens,
            output_tokens=result.output_tokens, latency_ms=result.latency_ms,
            created_by=actor,
        )  # fmt: skip
        session.add(draft)
        session.flush()
        for position, claim in enumerate([*result.claims, *result.unsupported]):
            session.add(
                DraftClaim(
                    draft_id=draft.id, position=position, section=claim.section,
                    facet=claim.facet, kind=claim.kind, text=claim.text,
                    cited_passage_ids=claim.cited_passage_ids, adapted=claim.adapted,
                    adaptation_note=claim.adaptation_note, verdict=claim.verdict,
                    checks={"checks": claim.checks, "entailment": claim.entailment,
                            "reasons": claim.reasons, "mismatches": claim.mismatches}
                    if claim.verdict else None,
                )
            )  # fmt: skip
        if actor is not None:
            verdicts = [claim.verdict or "not_verified" for claim in result.claims]
            audit.append(
                session,
                audit.AuditEventIn(
                    actor=actor, action="DRAFT_CREATED", draft_id=draft.id,
                    config_hash=result.config_hash,
                    model_id=(config.get("model") or {}).get("model_id"),
                    prompt_hash=config.get("prompt_hash"),
                    cited_passage_ids=sorted(
                        {pid for claim in result.claims for pid in claim.cited_passage_ids}
                    ),
                    details={
                        "status": result.status, "claims": len(result.claims),
                        "removed_by_the_gate": len(result.unsupported),
                        "verdicts": {v: verdicts.count(v) for v in sorted(set(verdicts))},
                        "not_drafted": len(result.refusals),
                    },
                ),
            )  # fmt: skip
        return draft.id
