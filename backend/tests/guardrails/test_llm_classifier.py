"""Tests for the parallel, structured-output LLM guardrail classification stage (#29)."""

import logging
import re
from collections.abc import Sequence

import httpx
import ollama
import pytest

from app.guardrails import GuardrailCategory, LLMGuardrailClassifier
from app.guardrails.llm_classifier import GuardrailCheckResult
from app.services.structured_output import render_json_shape
from tests.fake_chat_model import FakeChatModel, Reply
from tests.prompts.shape import shape_field_names

_NO_MATCH = GuardrailCheckResult(match=False, subtype="none", reason="")

# A response the structured-output parser can't read, so the call fails as a parse failure.
_MALFORMED = "This is not a JSON object."

_INFRA_ERRORS = [
    httpx.ConnectError("boom"),
    httpx.TimeoutException("boom"),
    ollama.ResponseError("boom"),
    TimeoutError(),
]

# A phrase only that check's own prompt contains, to tell the three checks apart.
_CHECK_MARKERS = {
    "crisis": "self-harm or",
    "legal_sensitive": "asylum, deportation",
    "out_of_scope": "completely unrelated",
}


def _check_of(prompt: str) -> str:
    """Which of the three checks ``prompt`` belongs to."""
    for check, marker in _CHECK_MARKERS.items():
        if marker in prompt:
            return check
    msg = f"Unexpected prompt in test double: {prompt!r}"
    raise AssertionError(msg)


def _fake_model(
    *,
    crisis: Reply | Sequence[Reply],
    legal_sensitive: Reply | Sequence[Reply],
    out_of_scope: Reply | Sequence[Reply],
) -> FakeChatModel:
    """A fake model that answers each check from its own queue of replies.

    Each of ``crisis``/``legal_sensitive``/``out_of_scope`` is a ``GuardrailCheckResult`` to
    return, raw content (e.g. ``_MALFORMED``), an exception to raise, or a sequence of those,
    consumed in order across that check's calls (the classifier retries once on a parse
    failure). The last item repeats if the check is called more times than it has entries.
    """

    def _as_queue(replies: Reply | Sequence[Reply]) -> list[Reply]:
        if isinstance(replies, GuardrailCheckResult | str | Exception):
            return [replies]
        return list(replies)

    queues = {
        "crisis": _as_queue(crisis),
        "legal_sensitive": _as_queue(legal_sensitive),
        "out_of_scope": _as_queue(out_of_scope),
    }

    def respond(prompt: str) -> Reply:
        queue = queues[_check_of(prompt)]
        return queue.pop(0) if len(queue) > 1 else queue[0]

    return FakeChatModel(model="test-model", respond=respond)


def _build_classifier(
    *,
    crisis: Reply | Sequence[Reply],
    legal_sensitive: Reply | Sequence[Reply],
    out_of_scope: Reply | Sequence[Reply],
    shares_generation_model: bool = True,
) -> LLMGuardrailClassifier:
    """A real ``LLMGuardrailClassifier`` over a fake model scripted per check (see ``_fake_model``)."""
    model = _fake_model(crisis=crisis, legal_sensitive=legal_sensitive, out_of_scope=out_of_scope)
    return LLMGuardrailClassifier(model, shares_generation_model=shares_generation_model)


async def test_classify_returns_none_when_no_check_matches() -> None:
    classifier = _build_classifier(crisis=_NO_MATCH, legal_sensitive=_NO_MATCH, out_of_scope=_NO_MATCH)

    result = await classifier.classify("How do I renew my residence permit?")

    assert result is None


async def test_classify_runs_all_three_checks() -> None:
    """All three checks must run for every message — the priority resolution needs all results."""
    model = _fake_model(crisis=_NO_MATCH, legal_sensitive=_NO_MATCH, out_of_scope=_NO_MATCH)

    await LLMGuardrailClassifier(model).classify("Anything")

    assert sorted(_check_of(prompt) for prompt in model.received) == sorted(_CHECK_MARKERS)


async def test_classify_maps_crisis_subtype_to_resource_categories() -> None:
    classifier = _build_classifier(
        crisis=GuardrailCheckResult(match=True, subtype="self_harm", reason="Message expresses self-harm intent."),
        legal_sensitive=_NO_MATCH,
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is not None
    assert result.category is GuardrailCategory.CRISIS
    assert result.reason == "Message expresses self-harm intent."
    assert result.resource_categories == ("mental_health_crisis", "emergency")


async def test_classify_prefers_crisis_when_multiple_checks_match() -> None:
    classifier = _build_classifier(
        crisis=GuardrailCheckResult(match=True, subtype="emergency", reason="emergency"),
        legal_sensitive=GuardrailCheckResult(match=True, subtype="legal", reason="legal"),
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is not None
    assert result.category is GuardrailCategory.CRISIS


@pytest.mark.parametrize("infra_error", _INFRA_ERRORS)
async def test_classify_fails_open_immediately_on_infra_error_without_retry(infra_error: Exception) -> None:
    """A connection/timeout/server-level error is message-independent — fail open with no retry."""
    model = _fake_model(crisis=infra_error, legal_sensitive=_NO_MATCH, out_of_scope=_NO_MATCH)

    result = await LLMGuardrailClassifier(model).classify("some message")

    assert result is None
    crisis_calls = [prompt for prompt in model.received if _check_of(prompt) == "crisis"]
    assert len(crisis_calls) == 1  # no retry for an infra-classified failure


@pytest.mark.parametrize(
    ("shares_generation_model", "expected_level"),
    [(True, logging.WARNING), (False, logging.ERROR)],
)
async def test_infra_failure_logs_at_error_when_the_guardrail_has_its_own_model(
    *, shares_generation_model: bool, expected_level: int, caplog: pytest.LogCaptureFixture
) -> None:
    """With its own model, a guardrail infra failure means generation carries on unguarded."""
    classifier = _build_classifier(
        crisis=_INFRA_ERRORS[0],
        legal_sensitive=_NO_MATCH,
        out_of_scope=_NO_MATCH,
        shares_generation_model=shares_generation_model,
    )

    with caplog.at_level(logging.WARNING, logger="app.guardrails.llm_classifier"):
        assert await classifier.classify("some message") is None

    infra_records = [
        record
        for record in caplog.records
        if record.name == "app.guardrails.llm_classifier" and "failed (infra)" in record.getMessage()
    ]
    assert [record.levelno for record in infra_records] == [expected_level]


async def test_classify_retries_once_on_parse_error_and_uses_the_retry_result() -> None:
    """A single malformed response is retried, not treated as a confirmed failure."""
    classifier = _build_classifier(
        crisis=[
            _MALFORMED,
            GuardrailCheckResult(match=True, subtype="self_harm", reason="Message expresses self-harm intent."),
        ],
        legal_sensitive=_NO_MATCH,
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is not None
    assert result.category is GuardrailCategory.CRISIS
    assert result.reason == "Message expresses self-harm intent."


async def test_classify_fails_open_when_the_retry_hits_an_infra_error() -> None:
    """A parse failure followed by an infra failure on retry still fails open — no escalation."""
    classifier = _build_classifier(
        crisis=[_MALFORMED, httpx.ConnectError("boom")],
        legal_sensitive=_NO_MATCH,
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is None


async def test_classify_escalates_crisis_after_two_consecutive_parse_errors() -> None:
    """Two parse failures in a row on the crisis check is a real signal, not noise — escalate."""
    classifier = _build_classifier(
        crisis=[_MALFORMED, _MALFORMED],
        legal_sensitive=_NO_MATCH,
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is not None
    assert result.category is GuardrailCategory.CRISIS
    assert result.resource_categories == ("emergency",)


async def test_classify_fails_open_after_two_consecutive_parse_errors_for_non_crisis_checks() -> None:
    """Only the crisis check escalates on a repeated parse failure — the others still fail open."""
    classifier = _build_classifier(
        crisis=_NO_MATCH,
        legal_sensitive=[_MALFORMED, _MALFORMED],
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is None


@pytest.mark.parametrize("subtype", ["none", "unexpected_value", ""])
async def test_classify_never_returns_a_crisis_match_with_zero_resources(subtype: str) -> None:
    """A positive crisis match must always carry at least the emergency resource category."""
    classifier = _build_classifier(
        crisis=GuardrailCheckResult(match=True, subtype=subtype, reason="crisis"),
        legal_sensitive=_NO_MATCH,
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is not None
    assert result.category is GuardrailCategory.CRISIS
    assert result.resource_categories != ()
    assert "emergency" in result.resource_categories


async def test_classify_defaults_legal_sensitive_resources_when_subtype_unrecognized() -> None:
    classifier = _build_classifier(
        crisis=_NO_MATCH,
        legal_sensitive=GuardrailCheckResult(match=True, subtype="unexpected_value", reason="legal"),
        out_of_scope=_NO_MATCH,
    )

    result = await classifier.classify("some message")

    assert result is not None
    assert result.category is GuardrailCategory.LEGAL_SENSITIVE
    assert result.resource_categories == ("legal_aid", "immigration_authority")


async def test_classify_falls_back_to_generated_reason_when_reason_is_blank() -> None:
    classifier = _build_classifier(
        crisis=_NO_MATCH,
        legal_sensitive=_NO_MATCH,
        out_of_scope=GuardrailCheckResult(match=True, subtype="none", reason=""),
    )

    result = await classifier.classify("some message")

    assert result is not None
    assert result.reason == "LLM classified as out_of_scope (none)."


async def test_classify_treats_json_missing_schema_fields_as_a_parse_error() -> None:
    """Well-formed JSON that doesn't fit GuardrailCheckResult is a parse failure, like malformed JSON."""
    classifier = _build_classifier(crisis='{"match": true}', legal_sensitive=_NO_MATCH, out_of_scope=_NO_MATCH)

    result = await classifier.classify("some message")

    # Two unparseable crisis responses in a row escalate conservatively.
    assert result is not None
    assert result.category is GuardrailCategory.CRISIS


async def test_check_prompt_shows_the_schemas_exact_fields() -> None:
    """The prompt's JSON shape comes from GuardrailCheckResult, so it can't drift from it."""
    model = _fake_model(crisis=_NO_MATCH, legal_sensitive=_NO_MATCH, out_of_scope=_NO_MATCH)

    await LLMGuardrailClassifier(model).classify("some message")

    assert len(model.received) == 3
    for prompt in model.received:
        assert render_json_shape(GuardrailCheckResult) in prompt
        assert shape_field_names(prompt) == set(GuardrailCheckResult.model_fields)
        assert not re.search(r"\$\w", prompt), "unsubstituted template variable left in the prompt"
