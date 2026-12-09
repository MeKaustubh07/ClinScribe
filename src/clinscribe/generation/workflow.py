"""The drafting workflow: a fixed sequence of steps, written as a LangGraph graph.

    validate -> plan_facets -> retrieve -> draft -> assemble
        \\________ (refused) ______________________/

Only `draft` calls a language model. Everything else is ordinary code, so it can be
tested exactly. The model has no tools: all it can do is return criteria, and
`assemble` throws away any criterion whose citations it cannot find among the
passages that were actually retrieved.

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
from clinscribe.retrieval.hybrid import HybridRetriever
from clinscribe.retrieval.types import RetrievalFilters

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


class State(TypedDict, total=False):
    raw_synopsis: dict[str, Any]
    filters: RetrievalFilters
    synopsis: Synopsis
    plan: list[FacetPlan]
    evidence: dict[str, list[Evidence]]
    drafted: dict[str, list[DraftedCriterion]]
    refusals: list[str]  # topic-level: listed under "Not drafted"
    fatal: list[str]  # draft-level: the whole draft is refused
    claims: list[Claim]
    rejected: list[RejectedClaim]


@dataclass
class DraftingWorkflow:
    retriever: HybridRetriever
    provider: LLMProvider
    model: ModelConfig
    config: WorkflowConfig = field(default_factory=WorkflowConfig)
    retrieval_config: dict[str, Any] = field(default_factory=dict)  # recorded, not used
    checklist: tuple[FacetPlan, ...] = CHECKLIST

    def __post_init__(self) -> None:
        self._budget = Budget()
        graph = StateGraph(State)
        graph.add_node("validate", self._validate)
        graph.add_node("plan_facets", self._plan_facets)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("draft", self._draft)
        graph.add_node("assemble", self._assemble)
        graph.add_edge(START, "validate")
        graph.add_conditional_edges(
            "validate",
            lambda state: "refused" if state.get("fatal") else "ok",
            {"refused": END, "ok": "plan_facets"},
        )
        graph.add_edge("plan_facets", "retrieve")
        graph.add_edge("retrieve", "draft")
        graph.add_edge("draft", "assemble")
        graph.add_edge("assemble", END)
        self._graph = graph.compile()

    # ---- what identifies this configuration -------------------------------------

    def run_config(self) -> dict[str, Any]:
        return {
            "task": "draft",
            "prompt_hash": PROMPT_HASH,
            "model": asdict(self.model),
            "workflow": asdict(self.config),
            "checklist": content_hash([asdict(plan) for plan in self.checklist]),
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
        return {"evidence": evidence, "refusals": refusals}

    def _draft(self, state: State) -> State:
        synopsis, evidence = state["synopsis"], state["evidence"]
        plans = [plan for plan in state["plan"] if plan.facet in evidence]

        def one(plan: FacetPlan) -> list[DraftedCriterion] | str:
            try:
                self._budget.check()
                prompt = user_prompt(synopsis, plan, evidence[plan.facet])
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
        refusals = list(state.get("refusals", []))
        for plan, outcome in zip(plans, outcomes, strict=True):
            if isinstance(outcome, str):
                refusals.append(outcome)
            elif not outcome:
                refusals.append(f"{plan.title}: no suitable precedent among the passages found.")
            else:
                drafted[plan.facet] = outcome
        return {"drafted": drafted, "refusals": refusals}

    def _assemble(self, state: State) -> State:
        """Citation integrity, then order and number under the template headings."""
        kept: list[tuple[FacetPlan, DraftedCriterion, list[str]]] = []
        rejected: list[RejectedClaim] = []
        refusals = list(state.get("refusals", []))
        seen: set[str] = set()
        for plan in state["plan"]:
            shown = {e.passage_id for e in state["evidence"].get(plan.facet, [])}
            before = len(kept)
            for criterion in state["drafted"].get(plan.facet, []):
                valid = [pid for pid in dict.fromkeys(criterion.cited_passage_ids) if pid in shown]
                fingerprint = " ".join(criterion.text.lower().split())
                if not valid:
                    reason = "cites no passage that was retrieved for this topic"
                elif fingerprint in seen:
                    reason = "repeats an earlier criterion"
                else:
                    seen.add(fingerprint)
                    kept.append((plan, criterion, valid))
                    continue
                rejected.append(RejectedClaim(facet=plan.facet, text=criterion.text, reason=reason))
            if plan.facet in state["drafted"] and len(kept) == before:
                refusals.append(f"{plan.title}: every drafted criterion failed the citation check.")

        claims: list[Claim] = []
        for kind, section in SECTIONS.items():
            for plan, criterion, valid in kept:
                if criterion.kind == kind:
                    number = 1 + sum(c.section == section for c in claims)
                    claims.append(
                        Claim(
                            number=number, section=section, facet=plan.facet, kind=criterion.kind,
                            text=criterion.text, cited_passage_ids=valid,
                            adapted=criterion.adapted, adaptation_note=criterion.adaptation_note,
                        )
                    )  # fmt: skip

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
        return {"claims": claims, "rejected": rejected, "refusals": refusals, "fatal": fatal}

    # ---- the entry point ------------------------------------------------------------

    def run(
        self,
        synopsis: dict[str, Any] | Synopsis,
        filters: RetrievalFilters | None = None,
        *,
        max_cost_usd: float | None = None,
        save_to: sessionmaker[Session] | None = None,
    ) -> DraftResult:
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
            evidence=state.get("evidence", {}),
            config_hash=content_hash(config),
            cost_usd=round(self._budget.spent_usd, 6),
            input_tokens=self._budget.input_tokens,
            output_tokens=self._budget.output_tokens,
            model_calls=self._budget.calls,
            cached_calls=self._budget.cached_calls,
            latency_ms=round((time.perf_counter() - begin) * 1000, 1),
        )
        if save_to is not None:
            result.draft_id = _save(save_to, raw, config, result)
        return result


def _save(
    session_factory: sessionmaker[Session],
    raw: dict[str, Any],
    config: dict[str, Any],
    result: DraftResult,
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
        )  # fmt: skip
        session.add(draft)
        session.flush()
        for position, claim in enumerate(result.claims):
            session.add(
                DraftClaim(
                    draft_id=draft.id, position=position, section=claim.section,
                    facet=claim.facet, kind=claim.kind, text=claim.text,
                    cited_passage_ids=claim.cited_passage_ids, adapted=claim.adapted,
                    adaptation_note=claim.adaptation_note,
                )
            )  # fmt: skip
        return draft.id
