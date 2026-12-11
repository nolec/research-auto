"""Fixture cards and explicit conservative assessment of incomplete observations.

No provider, source-selection decision or production ranking run is connected.
The incomplete mode never clusters observations or produces cards.
"""

from __future__ import annotations

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from typing import Mapping, Sequence

from src.contracts.validation import validate_contract, is_public_http_uri, is_timezone_aware_datetime
from src.extraction import development_slice


_ROOT = Path(__file__).resolve().parents[2]
_CARD_SCHEMA = json.loads((_ROOT / "schemas" / "opportunity-card.schema.json").read_text())
_PROMOTION_SCHEMA = json.loads(
    (_ROOT / "schemas" / "opportunity-promotion-receipt.schema.json").read_text()
)
_POLICY_VERSION = "deterministic-vertical-slice-v1"
_FIXTURE_SOURCE_VERSIONS = {"fixture": "deterministic-v1"}
_FIXTURE_TIME = "2026-09-03T00:00:00Z"
MIN_INDEPENDENT_AUTHORS = 5
MIN_INDEPENDENT_GROUPS = 3
MIN_RECENT_CASES = 10
MIN_LOSS_OBSERVATIONS = 2
MIN_MONEY_OBSERVATIONS = 2
MIN_SOLUTION_GAPS = 2


def _stable_id(prefix: str, value: str) -> str:
    return f"{prefix}-{sha256(value.encode()).hexdigest()[:16]}"


def _canonical_digest(value: object) -> str:
    return sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _is_sha256(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _require_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _evidence(observation: Mapping[str, object]) -> dict[str, object]:
    value = observation.get("evidence")
    if not isinstance(value, Mapping):
        raise ValueError("fixture observation requires evidence")
    return dict(value)


def _grouped_observations(
    observations: Sequence[Mapping[str, object]],
) -> dict[str, list[Mapping[str, object]]]:
    grouped: dict[str, list[Mapping[str, object]]] = {}
    for observation in observations:
        if observation.get("claim_supported", True) is not True:
            raise ValueError("unsupported claim cannot enter deterministic ranking")
        key = _require_string(observation.get("problem_key"), "problem_key")
        grouped.setdefault(" ".join(key.casefold().split()), []).append(observation)
    if not grouped:
        raise ValueError("vertical slice requires at least one fixture observation")
    return grouped


def _evidence_by_kind(
    evidence: Sequence[dict[str, object]], name: str | tuple[str, ...]
) -> list[dict[str, object]]:
    kinds = {name} if isinstance(name, str) else set(name)
    return [value for value in evidence if value.get("kind") in kinds]


def _unique_strings(values: Sequence[object]) -> list[str]:
    return sorted({value for value in values if isinstance(value, str) and value})


def _cluster_string(
    observations: Sequence[Mapping[str, object]], field: str
) -> str:
    values = {_require_string(observation.get(field), field) for observation in observations}
    if len(values) != 1:
        raise ValueError(f"cluster {field} must be consistent")
    return values.pop()


def _cluster_delivery_mode(observations: Sequence[Mapping[str, object]]) -> str:
    values = {observation.get("delivery_mode", "UNKNOWN") for observation in observations}
    if values - {"SOFTWARE", "SERVICE", "HYBRID", "UNKNOWN"}:
        raise ValueError("delivery_mode is invalid")
    if len(values) != 1:
        raise ValueError("cluster delivery_mode must be consistent")
    return str(values.pop())


def _cluster_not_productizable(observations: Sequence[Mapping[str, object]]) -> bool:
    values = {observation["productizable"] for observation in observations if "productizable" in observation}
    if any(not isinstance(value, bool) for value in values):
        raise ValueError("productizable must be boolean when supplied")
    return False in values


def _conservative_groups(
    observations: Sequence[Mapping[str, object]],
) -> list[list[Mapping[str, object]]]:
    """Merge fixture evidence whenever an independence signal overlaps.

    A shared author, supplied source group, thread/event/window key, or identical
    quote is treated as one group.  The policy intentionally prefers under-counting
    over representing correlated observations as independent evidence.
    """
    candidates = [
        observation
        for observation in observations
        if _evidence(observation).get("kind") not in {"counter", "blocker"}
    ]
    parent = list(range(len(candidates)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    seen: dict[tuple[str, str], int] = {}
    for index, observation in enumerate(candidates):
        evidence = _evidence(observation)
        markers = [
            ("author", _require_string(evidence.get("author_hash"), "author_hash")),
            (
                "source_group",
                _require_string(evidence.get("evidence_group_id"), "evidence_group_id"),
            ),
            ("quote", " ".join(_require_string(evidence.get("quote"), "quote").casefold().split())),
        ]
        for field in ("thread_key", "event_key", "time_window_key", "app_review_source"):
            value = observation.get(field)
            if isinstance(value, str) and value:
                markers.append((field, value))
        for marker in markers:
            previous = seen.setdefault(marker, index)
            union(index, previous)
    groups: dict[int, list[Mapping[str, object]]] = {}
    for index, observation in enumerate(candidates):
        groups.setdefault(find(index), []).append(observation)
    return list(groups.values())


def _conservative_group_count(observations: Sequence[Mapping[str, object]]) -> int:
    return len(_conservative_groups(observations))


def _build_card(problem_key: str, observations: Sequence[Mapping[str, object]]) -> dict[str, object]:
    evidence = [_evidence(observation) for observation in observations]
    actor = _cluster_string(observations, "observed_actor")
    statement = _cluster_string(observations, "problem_statement")
    scope_summary = _cluster_string(observations, "productizable_scope")
    delivery_mode = _cluster_delivery_mode(observations)

    supporting = [
        value for value in evidence if value.get("kind") not in {"counter", "blocker"}
    ]
    counters = _evidence_by_kind(evidence, "counter")
    blockers = _evidence_by_kind(evidence, "blocker")
    loss = _evidence_by_kind(evidence, "loss")
    money = _evidence_by_kind(evidence, ("money", "willingness_to_pay"))
    alternatives = _evidence_by_kind(evidence, "alternative")
    channels = _evidence_by_kind(evidence, "customer_channel")
    gaps = _evidence_by_kind(evidence, "solution_gap")
    authors = _unique_strings([value.get("author_hash") for value in supporting])
    group_count = _conservative_group_count(observations)
    for observation, value in zip(observations, evidence, strict=True):
        if observation.get("counter_critical") is True and value.get("kind") != "counter":
            raise ValueError("counter_critical requires counter evidence")
    critical_counter = any(
        observation.get("counter_critical") is True and value.get("kind") == "counter"
        for observation, value in zip(observations, evidence, strict=True)
    )
    unknown_independence = any(
        observation.get("independence_unknown") is True for observation in observations
    )

    evidence_reasons: list[str] = []
    if critical_counter:
        evidence_status = "CONFLICTING_EVIDENCE"
        evidence_reasons.append("critical counter-evidence")
    elif unknown_independence:
        evidence_status = "NEEDS_REVIEW"
        evidence_reasons.append("independence is unknown")
    elif (
        len(authors) >= MIN_INDEPENDENT_AUTHORS
        and group_count >= MIN_INDEPENDENT_GROUPS
        and len(supporting) >= MIN_RECENT_CASES
        and len(loss) >= MIN_LOSS_OBSERVATIONS
        and len(money) >= MIN_MONEY_OBSERVATIONS
    ):
        evidence_status = "EVIDENCE_BACKED"
        evidence_reasons.append("evidence thresholds passed")
    else:
        evidence_status = "INSUFFICIENT_EVIDENCE"
        evidence_reasons.append("evidence thresholds not met")

    explicit_not_productizable = _cluster_not_productizable(observations)
    if blockers or explicit_not_productizable:
        actionability_status = "NOT_ACTIONABLE"
        actionability_reason = "known blocker or non-productizable scope"
    elif alternatives and channels and len(gaps) >= MIN_SOLUTION_GAPS and delivery_mode != "UNKNOWN":
        actionability_status = "ACTIONABLE"
        actionability_reason = "actionability thresholds passed"
    else:
        actionability_status = "UNKNOWN"
        actionability_reason = "actionability evidence is incomplete"

    eligible = evidence_status == "EVIDENCE_BACKED" and actionability_status == "ACTIONABLE"
    if critical_counter or blockers or explicit_not_productizable:
        automatic_decision = "REJECT"
    elif eligible:
        automatic_decision = "REVIEW"
    else:
        automatic_decision = "HOLD"
    score = min(100, 10 * len(money) + 10 * len(loss) + 8 * len(gaps) + 4 * group_count) if eligible else 0
    uncertainties = ["Fixture-only output is not live product evidence."]
    if unknown_independence:
        uncertainties.append("Evidence independence is unknown.")
    if not eligible:
        uncertainties.append("Candidate is ineligible for review-value ranking.")

    card = {
        "card_id": _stable_id("card", problem_key),
        "cluster_id": _stable_id("cluster", problem_key),
        "observed_actor": actor,
        "inferred_customer_segment": None,
        "problem_statement": statement,
        "evidence_status": evidence_status,
        "actionability_status": actionability_status,
        "review_value_score": score,
        "independent_author_count": len(authors),
        "independent_evidence_group_count": group_count,
        "recent_case_count": len(supporting),
        "growth_status": "UNKNOWN",
        "loss_evidence": loss,
        "money_evidence": money,
        "current_alternatives": _unique_strings(
            [value.get("interpretation") for value in alternatives]
        ),
        "current_solution_evidence": alternatives,
        "customer_channel_evidence": channels,
        "productizable_scope": {
            "status": "NOT_PRODUCTIZABLE" if explicit_not_productizable else "PRODUCTIZABLE" if delivery_mode != "UNKNOWN" else "UNKNOWN",
            "delivery_mode": delivery_mode,
            "summary": scope_summary,
        },
        "known_blockers": blockers,
        "blocker_assessment": {
            "status": "BLOCKED" if blockers else "NONE_FOUND",
            "reasons": ["Fixture contains a blocker."] if blockers else ["No fixture blocker supplied."],
        },
        "solution_gap_evidence": gaps,
        "supporting_evidence": supporting,
        "counter_evidence": counters,
        "counter_assessment": {
            "status": "CRITICAL" if critical_counter else "NONE_CRITICAL",
            "reasons": ["Critical fixture counter-evidence supplied."] if critical_counter else ["No critical fixture counter-evidence supplied."],
        },
        "uncertainties": uncertainties,
        "automatic_decision": automatic_decision,
        "decision_reasons": evidence_reasons + [actionability_reason],
        "human_audit": None,
        "source_versions": _FIXTURE_SOURCE_VERSIONS,
        "model_version": "fixture-only",
        "prompt_version": "fixture-only",
        "policy_version": _POLICY_VERSION,
        "generated_at": _FIXTURE_TIME,
    }
    validate_contract(card, _CARD_SCHEMA)
    return card


def _exact_mapping(
    value: object, fields: tuple[str, ...], name: str
) -> Mapping[str, object]:
    if not isinstance(value, Mapping) or set(value) != set(fields):
        raise ValueError(f"{name} fields do not match extracted-observation-v1")
    return value


def _assess_extracted_observation(
    observations: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Assess one validated observation structurally, without inventing evidence.

    The snapshot does not contain the full source text: this does not revalidate
    quote truth or certify evidence independence, clustering, or actionability.
    """
    if not isinstance(observations, list) or len(observations) != 1:
        raise ValueError("extracted-observation-v1 requires exactly one observation")
    envelope = _exact_mapping(
        observations[0],
        ("status", "document_id", "observation", "abstention_reason"),
        "envelope",
    )
    _require_nonblank(envelope["document_id"], "document_id")
    if envelope["status"] == "ABSTAINED":
        if envelope["observation"] is not None:
            raise ValueError("abstention must not contain an observation")
        _require_nonblank(envelope["abstention_reason"], "abstention_reason")
        return _partial_result(envelope, abstained=True)
    if envelope["status"] != "OBSERVATION" or envelope["abstention_reason"] is not None:
        raise ValueError("invalid observation status or contradictory abstention reason")
    observation = _exact_mapping(
        envelope["observation"],
        ("source_metadata", "extracted", "evidence", "annotations", "unknowns"),
        "observation",
    )
    metadata = observation["source_metadata"]
    base_fields = {"source", "title", "source_url", "published_at"}
    if not isinstance(metadata, Mapping) or set(metadata) not in (
        base_fields, base_fields | {"author_hash", "community"},
    ):
        raise ValueError("source_metadata requires the legacy four or expanded six fields")
    for field in base_fields:
        _require_nonblank(metadata[field], field)
    for field in ("author_hash", "community"):
        if field in metadata and metadata[field] is not None:
            _require_nonblank(metadata[field], field)
    if not is_public_http_uri(metadata["source_url"]):
        raise ValueError("source_url must be an HTTP URI")
    if not is_timezone_aware_datetime(metadata["published_at"]):
        raise ValueError("published_at must include a timezone")
    extracted = _exact_mapping(
        observation["extracted"],
        ("actor", "problem", "context", "consequence"),
        "extracted",
    )
    for field, value in extracted.items():
        _require_nonblank(value, field)
    evidence = _exact_mapping(observation["evidence"], ("quote", "start", "end"), "evidence")
    quote = _require_nonblank(evidence["quote"], "quote")
    start, end = evidence["start"], evidence["end"]
    if (
        type(start) is not int or type(end) is not int
        or start < 0 or end <= start or end - start != len(quote)
    ):
        raise ValueError("evidence offsets must be integers matching quote length")
    annotations = _exact_mapping(
        observation["annotations"],
        ("observation_type", "problem_signal", "money_signal", "money_signal_type",
         "usable_evidence", "confidence"),
        "annotations",
    )
    # Reuse the extraction contract's enums without manufacturing a source document.
    if not isinstance(annotations["observation_type"], str) or annotations["observation_type"] not in development_slice._OBSERVATION_TYPES:
        raise ValueError("observation_type is invalid")
    for field in ("problem_signal", "money_signal", "usable_evidence"):
        if type(annotations[field]) is not bool:
            raise ValueError(f"{field} must be boolean")
    money_type = annotations["money_signal_type"]
    if annotations["money_signal"] is False:
        if money_type is not None:
            raise ValueError("money_signal_type must be null when signal is false")
    elif not isinstance(money_type, str) or money_type not in development_slice._MONEY_TYPES:
        raise ValueError("money_signal_type is invalid")
    confidence = annotations["confidence"]
    if (
        isinstance(confidence, bool) or not isinstance(confidence, (int, float))
        or not 0 <= confidence <= 1
    ):
        raise ValueError("confidence must be numeric and between zero and one")
    unknowns = _exact_mapping(
        observation["unknowns"],
        ("time_spent_seconds", "independent_author_count", "recurrence_count",
         "actual_payment", "willingness_to_pay"),
        "unknowns",
    )
    if any(value is not None for value in unknowns.values()):
        raise ValueError("unknown values must remain null in extracted-observation-v1")
    return _partial_result(envelope, abstained=False)


def _require_nonblank(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonblank string")
    return value


def _partial_result(envelope: Mapping[str, object], *, abstained: bool) -> dict[str, object]:
    return {
        "status": "ABSTAINED" if abstained else "PARTIAL_ASSESSMENT",
        "document_id": envelope["document_id"],
        "input_snapshot": deepcopy(envelope),
        "evidence_status": "NEEDS_REVIEW",
        "actionability_status": "UNKNOWN",
        "automatic_decision": "HOLD",
        "cluster_status": "NOT_ASSESSED",
        "cards": None,
        "decision_reasons": ["extraction_abstained"] if abstained else [
            "independence_not_established",
            "actionability_not_established",
            "cluster_identity_not_supplied",
        ],
    }


def build_vertical_slice(
    observations: Sequence[Mapping[str, object]],
    *,
    input_contract: str = "fixture-v1",
) -> list[dict[str, object]] | dict[str, object]:
    """Keep legacy cards by default; explicitly assess one incomplete extraction."""
    if input_contract == "extracted-observation-v1":
        return _assess_extracted_observation(observations)
    if input_contract != "fixture-v1":
        raise ValueError("unsupported input_contract")
    return [
        _build_card(problem_key, values)
        for problem_key, values in sorted(_grouped_observations(observations).items())
    ]



def evaluate_product_promotion(
    cards: Sequence[Mapping[str, object]],
    reviews: Sequence[Mapping[str, object]],
    *,
    model_run_receipt: Mapping[str, object],
    card_generation_receipt: Mapping[str, object],
    source_eligibility_receipts: Mapping[str, Mapping[str, object]],
) -> dict[str, object]:
    """Fail closed until model provenance, source eligibility, and review value agree."""
    reasons: set[str] = {"authoritative_producers_unavailable"}
    cards_hash = _canonical_digest(cards)
    reviews_hash = _canonical_digest(reviews)
    model_run_hash = _canonical_digest(model_run_receipt)
    generation_hash = _canonical_digest(card_generation_receipt)
    eligibility_hashes = {
        source: _canonical_digest(receipt)
        for source, receipt in sorted(source_eligibility_receipts.items())
    }
    card_ids = [card.get("card_id") for card in cards]
    if len(cards) < 3:
        reasons.add("insufficient_reviewed_cards")
    if any(
        card.get("model_version") == "fixture-only"
        or card.get("prompt_version") == "fixture-only"
        or card.get("policy_version") != "model-backed-promotion-v1"
        for card in cards
    ):
        reasons.add("fixture_only_provenance")

    required_sources = {
        source
        for card in cards
        for source in (
            card.get("source_versions", {}).keys()
            if isinstance(card.get("source_versions"), Mapping)
            else ()
        )
    }
    model_sources = model_run_receipt.get("sources")
    model_run_valid = (
        model_run_receipt.get("schema_version")
        == "model-calibration-run-receipt/v1"
        and model_run_receipt.get("status") == "success"
        and _is_sha256(model_run_receipt.get("output_sha256"))
        and isinstance(model_sources, list)
        and bool(model_sources)
        and all(isinstance(source, str) and source for source in model_sources)
        and isinstance(model_run_receipt.get("valid_count"), int)
        and not isinstance(model_run_receipt.get("valid_count"), bool)
        and int(model_run_receipt.get("valid_count", 0)) >= 3
        and model_run_receipt.get("invalid_count") == 0
    )
    if not model_run_valid:
        reasons.add("model_run_receipt_invalid")
    elif set(model_sources) != required_sources:
        reasons.add("card_sources_model_run_mismatch")

    generation_valid = (
        card_generation_receipt.get("schema_version")
        == "model-backed-card-generation-receipt/v1"
        and card_generation_receipt.get("status") == "CANDIDATE_ONLY"
        and _is_sha256(card_generation_receipt.get("model_run_receipt_sha256"))
        and _is_sha256(card_generation_receipt.get("cards_sha256"))
        and card_generation_receipt.get("promotion_allowed") is False
    )
    if not generation_valid:
        reasons.add("card_generation_receipt_invalid")
    else:
        if card_generation_receipt.get("model_run_receipt_sha256") != model_run_hash:
            reasons.add("card_generation_model_run_mismatch")
        if card_generation_receipt.get("cards_sha256") != cards_hash:
            reasons.add("card_set_mismatch")

    eligible_sources: set[str] = set()
    for source, eligibility in source_eligibility_receipts.items():
        if (
            eligibility.get("schema_version") == "source-eligibility-receipt/v1"
            and eligibility.get("source") == source
            and eligibility.get("status") == "ELIGIBLE"
            and eligibility.get("secondary_review_count") == 5
            and _is_sha256(eligibility.get("report_sha256"))
            and _is_sha256(eligibility.get("policy_sha256"))
        ):
            eligible_sources.add(source)
    if not required_sources or eligible_sources != required_sources:
        reasons.add("source_not_officially_eligible")

    reviews_by_card: dict[object, Mapping[str, object]] = {}
    for review in reviews:
        card_id = review.get("card_id")
        if card_id in reviews_by_card:
            reasons.add("duplicate_card_review")
        reviews_by_card[card_id] = review
    reviewed = [reviews_by_card.get(card_id) for card_id in card_ids]
    if any(review is None for review in reviewed) or len(set(card_ids)) != len(card_ids):
        reasons.add("insufficient_reviewed_cards")

    durations: list[int] = []
    for review in reviewed:
        if review is None:
            continue
        duration = review.get("duration_seconds")
        if isinstance(duration, bool) or not isinstance(duration, int) or duration <= 0:
            reasons.add("invalid_review_duration")
        else:
            durations.append(duration)
            if duration > 300:
                reasons.add("review_time_exceeded")
        if review.get("evidence_trace_complete") is not True:
            reasons.add("evidence_trace_incomplete")
        if review.get("decision") not in {"REVIEW", "HOLD", "REJECT"}:
            reasons.add("invalid_human_decision")
        reviewer_id = review.get("reviewer_id")
        if not isinstance(reviewer_id, str) or not reviewer_id.strip():
            reasons.add("reviewer_identity_missing")

    failure_reasons = sorted(reasons)
    receipt = {
        "schema_version": "opportunity-promotion-receipt/v1",
        "status": "BLOCKED" if failure_reasons else "PASS",
        "product_promotion_allowed": not failure_reasons,
        "card_count": len(cards),
        "reviewed_card_count": sum(review is not None for review in reviewed),
        "max_review_duration_seconds": max(durations, default=0),
        "source_eligibility_required": True,
        "required_sources": sorted(required_sources),
        "model_run_receipt_sha256": model_run_hash,
        "card_generation_receipt_sha256": generation_hash,
        "cards_sha256": cards_hash,
        "reviews_sha256": reviews_hash,
        "source_eligibility_receipt_sha256": eligibility_hashes,
        "failure_reasons": failure_reasons,
    }
    validate_contract(receipt, _PROMOTION_SCHEMA)
    return receipt


def render_card_markdown(card: Mapping[str, object]) -> str:
    """Render the same decision surface carried by the machine-readable Card."""
    lines = [
        f"# {card['problem_statement']}",
        "",
        f"- Card: {card['card_id']}",
        f"- Cluster: {card['cluster_id']}",
        f"- Evidence: {card['evidence_status']}",
        f"- Actionability: {card['actionability_status']}",
        f"- Review value: {card['review_value_score']}",
        f"- Provenance: {card['model_version']} / {card['policy_version']}",
        f"- Decision: {card['automatic_decision']}",
        "",
        "## Decision reasons",
    ]
    lines.extend(f"- {reason}" for reason in card["decision_reasons"])
    lines.extend(("", "## Uncertainties"))
    lines.extend(f"- {uncertainty}" for uncertainty in card["uncertainties"])
    for heading, field in (
        ("Supporting evidence", "supporting_evidence"),
        ("Counter evidence", "counter_evidence"),
        ("Blocker evidence", "known_blockers"),
    ):
        lines.extend(("", f"## {heading}"))
        evidence = card[field]
        if not evidence:
            lines.append("- None")
            continue
        lines.extend(
            f"- {value['evidence_id']}: {value['source_url']}"
            for value in evidence
        )
    return "\n".join(lines)
