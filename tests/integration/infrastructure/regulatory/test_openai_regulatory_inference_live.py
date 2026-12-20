"""Bounded verification through the existing Regulatory Intelligence adapter."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import runpy
import warnings
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal
from unittest.mock import patch

import httpx2
import pytest
from openai import APIStatusError, APITimeoutError, OpenAIError
from openai.types.responses import ParsedResponse
from pydantic import SecretStr, ValidationError

from energy_trading.application.errors import DependencyUnavailableError
from energy_trading.application.ports.document_extraction import ExtractedDocumentChunk
from energy_trading.domain.models.regulatory import RegulatoryConstraint
from energy_trading.infrastructure.openai.client import create_openai_client
from energy_trading.infrastructure.regulatory.openai_constraint_inference import (
    _INFERENCE_INSTRUCTIONS,
    OpenAIRegulatoryConstraintInferenceAdapter,
    _ProviderConstraintCandidate,
    _ProviderInferenceEnvelope,
)
from energy_trading.shared.config.openai import OpenAISettings, load_openai_settings

_MODEL = "gpt-6-luna"
_DOCUMENT_ID = "synthetic-cedar-market-rule-cm1"
_CHUNK_ID = "synthetic-cedar-market-rule-cm1-chunk-1"
_BASE_URL = "https://api.openai.com/v1"
_ENDPOINT = f"{_BASE_URL}/responses"
_MARKER = "openai_integration"
_OPT_IN = "ENERGY_RUN_OPENAI_INTEGRATION"
_MODEL_ENV = "ENERGY_REGULATORY_CONSTRAINT_INFERENCE_MODEL"
_KEY_ENV = "ENERGY_OPENAI_API_KEY"
_LIVE_NODE = (
    "tests/integration/infrastructure/regulatory/test_openai_regulatory_inference_live.py"
    "::test_live_openai_regulatory_inference"
)
_SDK_TIMEOUT_SECONDS = 30.0
_DEADLINE_SECONDS = 45.0
_EFFECTIVE_FROM = date(2030, 1, 1)
_MAXIMUM = 7.0
_CM1_ID = re.compile(r"(?:cedar market )?(?:rule )?cm[ -]?1")
_BID_LIMIT_TYPES = frozenset(
    {
        "bid cap",
        "bid ceiling",
        "bid limit",
        "bid power cap",
        "bid power ceiling",
        "bid power limit",
        "max bid",
        "max bid power",
        "maximum accepted bid",
        "maximum accepted bid power",
        "maximum bid",
        "maximum bid limit",
        "maximum bid power",
    }
)
_CM1_DESCRIPTION = re.compile(
    r"(?:(?:under )?(?:cedar market )?rule cm[ -]?1[:,] )?"
    r"(?:"
    r"(?:the )?(?:maximum|max) (?:accepted )?bid(?: power)? (?:is|of|shall be)"
    r"|(?:accepted )?bids? (?:must not|shall not|may not|cannot) exceed"
    r"|(?:accepted )?(?:bids are|bid is) capped at"
    r"|(?:the )?bid(?: power)? (?:cap|ceiling) is"
    r") 7(?:\.0+)? mw"
    r"(?: (?:effective(?: on)?|from) 2030-01-01)?\.?"
)
_CHUNK = ExtractedDocumentChunk(
    document_id=_DOCUMENT_ID,
    chunk_id=_CHUNK_ID,
    ordinal=0,
    text=(
        "Cedar Market is a fictional electricity market. "
        "Rule CM-1 takes effect on 2030-01-01. "
        "The maximum accepted bid power is 7 MW."
    ),
)
_FIXTURE_INSTRUCTION = (
    "For this single-constraint fixture, use the rule identifier exactly as written in the "
    "supplied source text as constraint_id. Exclude the word Rule and do not add prefixes "
    "or suffixes."
)
_SENTINEL = "synthetic-secret-chunk-268-do-not-report"
_USAGE_SENTINEL = "synthetic-usage-sentinel-268-r1"


class _VerificationError(Exception):
    """Test-local failure with a fixed public category."""

    def __init__(self, category: str, *, diagnostic: _SemanticDiagnostic | None = None) -> None:
        super().__init__(category)
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class _Usage:
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None


type _Mismatch = Literal[
    "effective_start_mismatch",
    "unexpected_end_date",
    "unexpected_minimum",
    "incorrect_maximum",
    "incorrect_unit",
    "unexpected_currency",
    "rule_identity_mismatch",
    "constraint_type_mismatch",
    "description_mismatch",
]


@dataclass(frozen=True)
class _SemanticDiagnostic:
    mismatches: tuple[_Mismatch, ...]
    usage: _Usage
    attempts: int
    cleanup: Literal["closed", "failed"]

    def report(self) -> dict[str, object]:
        return {
            "model": _MODEL,
            "requests_attempted": self.attempts,
            "completion": "completed",
            "semantic_validation": "failed",
            "semantic_mismatches": self.mismatches,
            "input_tokens": self.usage.input_tokens,
            "output_tokens": self.usage.output_tokens,
            "total_tokens": self.usage.total_tokens,
            "evidence_validated": True,
            "canonical_conversion": "not_reached",
            "client_cleanup": self.cleanup,
        }


@dataclass(frozen=True)
class _Verified:
    constraint: RegulatoryConstraint
    usage: _Usage
    attempts: int
    closed: bool

    def report(self) -> dict[str, object]:
        return {
            "model": _MODEL,
            "requests_attempted": self.attempts,
            "completion": "completed",
            "input_tokens": self.usage.input_tokens,
            "output_tokens": self.usage.output_tokens,
            "total_tokens": self.usage.total_tokens,
            "canonical_constraint_count": 1,
            "effective_from": _EFFECTIVE_FROM.isoformat(),
            "maximum_value": _MAXIMUM,
            "unit": "MW",
            "evidence_validated": True,
            "client_cleanup": "closed",
        }


class _OneRequest:
    def __init__(self) -> None:
        self.attempts = 0

    async def __call__(self, request: httpx2.Request) -> None:
        if request.method != "POST" or str(request.url) != _ENDPOINT:
            raise _VerificationError("unexpected_request")
        if self.attempts:
            raise _VerificationError("request_budget_exhausted")
        self.attempts += 1


def _live_settings(explicit_args: tuple[str, ...], targets: list[str]) -> OpenAISettings:
    marker_selected = ("-m", _MARKER) in zip(explicit_args, explicit_args[1:], strict=False)
    if (
        not marker_selected
        or _LIVE_NODE not in explicit_args
        or targets != [_LIVE_NODE]
        or os.getenv(_OPT_IN) != "1"
    ):
        pytest.skip("requires exact live test selection and ENERGY_RUN_OPENAI_INTEGRATION=1")
    if os.getenv(_MODEL_ENV) != _MODEL:
        pytest.fail("invalid_model_configuration", pytrace=False)
    try:
        return load_openai_settings(env_file=None)
    except Exception:
        pass
    pytest.fail("invalid_openai_configuration", pytrace=False)


def _token_count(value: object) -> int | None:
    # SDK response construction can leave values that contradict its type annotations.
    return value if type(value) is int and value >= 0 else None


def _check_response(
    response: ParsedResponse[_ProviderInferenceEnvelope],
) -> tuple[_ProviderConstraintCandidate, _Usage]:
    if response.status != "completed":
        category = (
            "response_incomplete" if response.status == "incomplete" else "response_not_completed"
        )
        raise _VerificationError(category)
    messages = [item for item in response.output if item.type == "message"]
    if any(item.status != "completed" for item in messages):
        raise _VerificationError("response_incomplete")
    parts = [part for item in messages for part in item.content]
    if any(part.type == "refusal" for part in parts):
        raise _VerificationError("response_refusal")
    envelope = response.output_parsed
    if envelope is None:
        raise _VerificationError("missing_parsed_output")
    if sum(part.type == "output_text" for part in parts) != 1:
        raise _VerificationError("unexpected_parsed_output_count")
    if len(envelope.constraints) != 1:
        raise _VerificationError("unexpected_constraint_count")
    (candidate,) = envelope.constraints
    if candidate.evidence_chunk_ids != (_CHUNK_ID,) or candidate.source_document_id != _DOCUMENT_ID:
        raise _VerificationError("unexpected_evidence")
    usage = response.usage
    return candidate, _Usage(
        input_tokens=_token_count(getattr(usage, "input_tokens", None)),
        output_tokens=_token_count(getattr(usage, "output_tokens", None)),
        total_tokens=_token_count(getattr(usage, "total_tokens", None)),
    )


def _semantic_mismatches(candidate: _ProviderConstraintCandidate) -> tuple[_Mismatch, ...]:
    identity = " ".join(candidate.constraint_id.casefold().replace("_", " ").split())
    constraint_type = " ".join(re.split(r"[\s_-]+", candidate.constraint_type.casefold()))
    description = " ".join(candidate.description.casefold().split())
    checks: tuple[tuple[_Mismatch, bool], ...] = (
        ("effective_start_mismatch", candidate.effective_from != _EFFECTIVE_FROM),
        ("unexpected_end_date", candidate.effective_to is not None),
        ("unexpected_minimum", candidate.minimum_value is not None),
        ("incorrect_maximum", candidate.maximum_value != _MAXIMUM),
        ("incorrect_unit", candidate.unit != "MW"),
        ("unexpected_currency", candidate.currency is not None),
        ("rule_identity_mismatch", _CM1_ID.fullmatch(identity) is None),
        ("constraint_type_mismatch", constraint_type not in _BID_LIMIT_TYPES),
        ("description_mismatch", _CM1_DESCRIPTION.fullmatch(description) is None),
    )
    return tuple(code for code, mismatched in checks if mismatched)


async def _perform(
    settings: OpenAISettings, *, transport: httpx2.AsyncBaseTransport | None, deadline: float
) -> _Verified:
    request_limit = _OneRequest()
    observed: tuple[_ProviderConstraintCandidate, _Usage] | None = None
    mismatches: tuple[_Mismatch, ...] = ()
    rejection: _VerificationError | None = None
    try:
        async with (
            create_openai_client(settings) as base,
            httpx2.AsyncClient(
                transport=(
                    transport
                    if transport is not None
                    else httpx2.AsyncHTTPTransport(trust_env=False, retries=0)
                ),
                trust_env=False,
                follow_redirects=False,
                event_hooks={"request": [request_limit]},
            ) as http,
            base.with_options(
                base_url=_BASE_URL,
                http_client=http,
                max_retries=0,
                timeout=_SDK_TIMEOUT_SECONDS,
            ) as client,
        ):
            responses = client.responses
            parse = responses.parse

            async def bounded_parse(
                *,
                model: str,
                input: str,
                instructions: str,
                text_format: type[_ProviderInferenceEnvelope],
            ) -> ParsedResponse[_ProviderInferenceEnvelope]:
                nonlocal observed, mismatches, rejection
                if model != _MODEL:
                    raise _VerificationError("unapproved_model")
                with warnings.catch_warnings():
                    # The SDK may reserialize malformed usage and include raw values in warnings.
                    warnings.filterwarnings(
                        "ignore",
                        message=r"Pydantic serializer warnings:",
                        category=UserWarning,
                        module=r"pydantic\.main",
                    )
                    response = await parse(
                        model=model,
                        input=input,
                        instructions=f"{instructions}\n\n{_FIXTURE_INSTRUCTION}",
                        text_format=text_format,
                        reasoning={"effort": "none"},
                        max_output_tokens=512,
                        service_tier="default",
                        store=False,
                        stream=False,
                    )
                observed = _check_response(response)
                candidate, _ = observed
                mismatches = _semantic_mismatches(candidate)
                if mismatches:
                    rejection = _VerificationError("unexpected_constraint")
                    raise rejection
                return response

            adapter = OpenAIRegulatoryConstraintInferenceAdapter(client=client, model=_MODEL)
            with patch.object(responses, "parse", bounded_parse):
                async with asyncio.timeout(deadline):
                    constraints = await adapter.infer(chunks=(_CHUNK,))
    except Exception as exc:
        if rejection is None or observed is None:
            raise
        # A cleanup exception can replace the semantic rejection during context exit.
        closed = exc is rejection and base.is_closed() and http.is_closed and client.is_closed()
        diagnostic = _SemanticDiagnostic(
            mismatches=mismatches,
            usage=observed[1],
            attempts=request_limit.attempts,
            cleanup="closed" if closed else "failed",
        )
        raise _VerificationError("unexpected_constraint", diagnostic=diagnostic) from None

    if not (base.is_closed() and http.is_closed and client.is_closed()):
        raise _VerificationError("client_cleanup_failed")
    if request_limit.attempts != 1:
        raise _VerificationError("unexpected_request_count")
    if observed is None or len(constraints) != 1:
        raise _VerificationError("unexpected_canonical_count")
    candidate, usage = observed
    (constraint,) = constraints
    if not isinstance(constraint, RegulatoryConstraint) or constraint.model_dump() != (
        candidate.model_dump(exclude={"evidence_chunk_ids"})
    ):
        raise _VerificationError("canonical_constraint_mismatch")
    return _Verified(constraint, usage, request_limit.attempts, closed=True)


def _failure_category(exc: Exception) -> str:
    if isinstance(exc, _VerificationError):
        return str(exc)
    if isinstance(exc, TimeoutError):
        return "overall_deadline"
    if isinstance(exc, ValidationError) or (
        isinstance(exc, DependencyUnavailableError) and isinstance(exc.__cause__, ValidationError)
    ):
        return "invalid_structured_output"
    if isinstance(exc, DependencyUnavailableError) and isinstance(exc.__cause__, OpenAIError):
        exc = exc.__cause__
    if isinstance(exc, APITimeoutError):
        return "provider_timeout"
    if isinstance(exc, APIStatusError):
        if exc.status_code in {401, 403}:
            return "provider_authentication"
        if exc.status_code == 429:
            return "provider_rate_limited"
        if exc.status_code >= 500:
            return "provider_server_error"
        return "provider_status_error"
    if isinstance(exc, (OpenAIError, DependencyUnavailableError)):
        return "provider_unavailable"
    return "verification_failed"


async def _verify(
    settings: OpenAISettings,
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    deadline: float = _DEADLINE_SECONDS,
) -> _Verified:
    previous_log_level = logging.root.manager.disable
    logging.disable(2**31 - 1)
    try:
        with pytest.MonkeyPatch.context() as environment:
            for name in tuple(os.environ):
                if name.startswith("OPENAI_"):
                    environment.delenv(name)
            return await _perform(settings, transport=transport, deadline=deadline)
    except Exception as exc:
        category = _failure_category(exc)
        diagnostic = exc.diagnostic if isinstance(exc, _VerificationError) else None
    finally:
        logging.disable(previous_log_level)
    raise _VerificationError(category, diagnostic=diagnostic)


@pytest.mark.openai_integration
async def test_live_openai_regulatory_inference(request: pytest.FixtureRequest) -> None:
    settings = _live_settings(request.config.invocation_params.args, request.config.args)
    failure = None
    try:
        verified = await _verify(settings)
    except _VerificationError as exc:
        failure = str(exc)
        if exc.diagnostic is not None:
            print(json.dumps(exc.diagnostic.report()))
    else:
        print(json.dumps(verified.report()))
    if failure is not None:
        pytest.fail(failure, pytrace=False)


def _candidate(**changes: object) -> dict[str, object]:
    return {
        "constraint_id": "CM-1",
        "constraint_type": "maximum_bid_power",
        "description": "The maximum accepted bid power is 7 MW.",
        "effective_from": "2030-01-01",
        "effective_to": None,
        "minimum_value": None,
        "maximum_value": 7,
        "unit": "MW",
        "currency": None,
        "source_document_id": _DOCUMENT_ID,
        "evidence_chunk_ids": [_CHUNK_ID],
        **changes,
    }


def _response(
    candidates: Iterable[dict[str, object]],
    *,
    status: str = "completed",
    content: list[dict[str, object]] | None = None,
    usage_changes: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "id": "resp_synthetic",
        "object": "response",
        "created_at": 0,
        "model": _MODEL,
        "status": status,
        "incomplete_details": {"reason": "max_output_tokens"} if status == "incomplete" else None,
        "output": [
            {
                "type": "message",
                "id": "msg_synthetic",
                "status": status,
                "role": "assistant",
                "content": content
                if content is not None
                else [
                    {
                        "type": "output_text",
                        "text": json.dumps({"constraints": list(candidates)}),
                        "annotations": [],
                    }
                ],
            }
        ],
        "parallel_tool_calls": False,
        "tool_choice": "none",
        "tools": [],
        "usage": {
            "input_tokens": 90,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 80,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 170,
            **(usage_changes or {}),
        },
    }


async def test_incomplete_response_with_valid_payload_fails_closed() -> None:
    transport = _MockTransport(
        lambda _: httpx2.Response(200, json=_response([_candidate()], status="incomplete"))
    )

    with pytest.raises(_VerificationError, match="response_incomplete"):
        await _verify(_synthetic_settings(), transport=transport)
    assert len(transport.requests) == 1
    assert transport.closed


class _MockTransport(httpx2.MockTransport):
    def __init__(
        self,
        handler: (
            Callable[[httpx2.Request], httpx2.Response]
            | Callable[[httpx2.Request], Coroutine[None, None, httpx2.Response]]
        ),
    ) -> None:
        super().__init__(handler)
        self.requests: list[httpx2.Request] = []
        self.closed = False

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return await super().handle_async_request(request)

    async def aclose(self) -> None:
        await super().aclose()
        self.closed = True


def _synthetic_settings() -> OpenAISettings:
    return OpenAISettings(api_key=SecretStr(_SENTINEL), _env_file=None)


def test_discovery_loads_no_settings_or_client() -> None:
    with (
        patch("energy_trading.shared.config.openai.load_openai_settings") as load,
        patch("energy_trading.infrastructure.openai.client.create_openai_client") as create,
    ):
        runpy.run_path(__file__)
    load.assert_not_called()
    create.assert_not_called()


@pytest.mark.parametrize(
    ("flag", "explicit_args", "targets"),
    [
        (None, ("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE]),
        ("", ("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE]),
        ("true", ("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE]),
        ("01", ("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE]),
        ("1 ", ("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE]),
        ("1", (), ["tests"]),
        ("1", ("-m", _MARKER), ["tests"]),
        ("1", (_LIVE_NODE,), [_LIVE_NODE]),
        ("1", ("-m", _MARKER, _LIVE_NODE, "tests"), [_LIVE_NODE, "tests"]),
    ],
)
def test_live_case_skips_before_openai_settings(
    monkeypatch: pytest.MonkeyPatch,
    flag: str | None,
    explicit_args: tuple[str, ...],
    targets: list[str],
) -> None:
    if flag is None:
        monkeypatch.delenv(_OPT_IN, raising=False)
    else:
        monkeypatch.setenv(_OPT_IN, flag)
    with (
        patch(f"{__name__}.load_openai_settings") as load,
        patch(f"{__name__}.create_openai_client") as create,
        pytest.raises(pytest.skip.Exception, match="requires exact live test selection"),
    ):
        _live_settings(explicit_args, targets)
    load.assert_not_called()
    create.assert_not_called()


@pytest.mark.parametrize("model", [None, "gpt-6-luna-preview", "GPT-6-LUNA", "gpt-6-luna "])
def test_selected_live_case_rejects_unapproved_model(
    monkeypatch: pytest.MonkeyPatch, model: str | None
) -> None:
    monkeypatch.setenv(_OPT_IN, "1")
    if model is None:
        monkeypatch.delenv(_MODEL_ENV, raising=False)
    else:
        monkeypatch.setenv(_MODEL_ENV, model)
    with (
        patch(f"{__name__}.load_openai_settings") as load,
        pytest.raises(pytest.fail.Exception, match="^invalid_model_configuration$"),
    ):
        _live_settings(("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE])
    load.assert_not_called()


@pytest.mark.parametrize("key", [None, "  "])
def test_selected_live_case_rejects_missing_or_blank_key(
    monkeypatch: pytest.MonkeyPatch, key: str | None
) -> None:
    monkeypatch.setenv(_OPT_IN, "1")
    monkeypatch.setenv(_MODEL_ENV, _MODEL)
    if key is None:
        monkeypatch.delenv(_KEY_ENV, raising=False)
    else:
        monkeypatch.setenv(_KEY_ENV, key)
    with (
        patch(f"{__name__}.create_openai_client") as create,
        pytest.raises(pytest.fail.Exception, match="^invalid_openai_configuration$") as failure,
    ):
        _live_settings(("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE])
    create.assert_not_called()
    assert failure.value.__context__ is None


def test_selected_live_case_sanitizes_invalid_settings_and_disables_dotenv(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(_OPT_IN, "1")
    monkeypatch.setenv(_MODEL_ENV, _MODEL)
    validation_error = ValidationError.from_exception_data(
        "OpenAISettings",
        [{"type": "string_type", "loc": ("api_key",), "input": {"value": _SENTINEL}}],
    )
    with (
        patch(f"{__name__}.load_openai_settings", side_effect=validation_error) as load,
        pytest.raises(pytest.fail.Exception, match="^invalid_openai_configuration$") as failure,
    ):
        _live_settings(("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE])
    load.assert_called_once_with(env_file=None)
    assert _SENTINEL not in str(failure.value) + caplog.text
    assert failure.value.__context__ is None


def test_selected_live_case_loads_explicit_in_memory_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(_OPT_IN, "1")
    monkeypatch.setenv(_MODEL_ENV, _MODEL)
    monkeypatch.setenv(_KEY_ENV, _SENTINEL)
    assert _live_settings(("-m", _MARKER, _LIVE_NODE), [_LIVE_NODE]) == _synthetic_settings()


async def test_sdk_request_and_canonical_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "https://unexpected.example/v1")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", f"X-Private-Sentinel: {_SENTINEL}")
    monkeypatch.setenv("OPENAI_ORG_ID", _SENTINEL)
    monkeypatch.setenv("OPENAI_PROJECT_ID", _SENTINEL)
    transport = _MockTransport(lambda _: httpx2.Response(200, json=_response([_candidate()])))

    verified = await _verify(_synthetic_settings(), transport=transport)

    (request,) = transport.requests
    assert request.method == "POST"
    assert str(request.url) == _ENDPOINT
    assert "x-private-sentinel" not in request.headers
    assert "openai-organization" not in request.headers
    assert "openai-project" not in request.headers
    assert os.environ["OPENAI_BASE_URL"] == "https://unexpected.example/v1"
    assert request.extensions["timeout"] == dict.fromkeys(
        ("connect", "read", "write", "pool"), _SDK_TIMEOUT_SECONDS
    )
    body = json.loads(request.content)
    assert body["model"] == _MODEL
    assert body["reasoning"] == {"effort": "none"}
    assert body["max_output_tokens"] == 512
    assert body["service_tier"] == "default"
    assert body["store"] is False
    assert body["stream"] is False
    assert body["input"] == (
        "chunk_id: synthetic-cedar-market-rule-cm1-chunk-1\n"
        "document_id: synthetic-cedar-market-rule-cm1\n"
        "ordinal: 0\n"
        "text:\n"
        "Cedar Market is a fictional electricity market. "
        "Rule CM-1 takes effect on 2030-01-01. "
        "The maximum accepted bid power is 7 MW."
    )
    assert body["instructions"] == (
        _INFERENCE_INSTRUCTIONS + "\n\n"
        "For this single-constraint fixture, use the rule identifier exactly as written in the "
        "supplied source text as constraint_id. Exclude the word Rule and do not add prefixes "
        "or suffixes."
    )
    assert set(body) == {
        "model",
        "input",
        "instructions",
        "text",
        "reasoning",
        "max_output_tokens",
        "service_tier",
        "store",
        "stream",
    }
    fmt = body["text"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["strict"] is True
    schema = fmt["schema"]
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["constraints"]
    assert schema["properties"]["constraints"]["items"] == {
        "$ref": "#/$defs/_ProviderConstraintCandidate"
    }
    candidate = schema["$defs"]["_ProviderConstraintCandidate"]
    assert candidate["additionalProperties"] is False
    assert set(candidate["required"]) == set(_candidate())
    assert candidate["properties"]["evidence_chunk_ids"]["minItems"] == 1
    assert isinstance(verified.constraint, RegulatoryConstraint)
    assert verified.constraint.constraint_id == "CM-1"
    assert verified.constraint.maximum_value == 7
    assert verified.constraint.unit == "MW"
    assert verified.constraint.effective_from == date(2030, 1, 1)
    assert verified.constraint.source_document_id == _DOCUMENT_ID
    assert verified.closed and transport.closed
    assert verified.report() == {
        "model": "gpt-6-luna",
        "requests_attempted": 1,
        "completion": "completed",
        "input_tokens": 90,
        "output_tokens": 80,
        "total_tokens": 170,
        "canonical_constraint_count": 1,
        "effective_from": "2030-01-01",
        "maximum_value": 7,
        "unit": "MW",
        "evidence_validated": True,
        "client_cleanup": "closed",
    }


async def test_completed_response_without_usage_reports_unavailable_counts() -> None:
    payload = {**_response([_candidate()]), "usage": None}
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))
    verified = await _verify(_synthetic_settings(), transport=transport)
    assert verified.usage == _Usage(None, None, None)
    assert transport.closed


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"description": "There is no maximum bid of 7 MW."}, id="denies-max"),
        pytest.param(
            {"description": "The maximum accepted bid power is 8 MW. The minimum bid is 7 MW."},
            id="different-max-plus-min",
        ),
        pytest.param(
            {"description": "The maximum accepted bid power is -7 MW."}, id="negative-max"
        ),
        pytest.param(
            {"description": "The minimum bid is 7 MW, but the maximum bid is 9 MW."},
            id="min-in-same-sentence",
        ),
        pytest.param({"constraint_type": "minimum_bid_power"}, id="contradictory-type"),
        pytest.param({"constraint_id": "CM-2"}, id="wrong-rule-id"),
    ],
)
async def test_fixture_rejects_contradictory_meaning(changes: dict[str, object]) -> None:
    transport = _MockTransport(
        lambda _: httpx2.Response(200, json=_response([_candidate(**changes)]))
    )

    with pytest.raises(_VerificationError, match="^unexpected_constraint$"):
        await _verify(_synthetic_settings(), transport=transport)
    assert transport.closed


@pytest.mark.parametrize(
    ("identity", "kind", "description"),
    [
        ("CM-1", "maximum_bid_power", "The maximum accepted bid power is 7 MW."),
        ("Rule CM-1", "bid_limit", "Bids must not exceed 7 MW."),
        ("Cedar Market Rule CM_1", "Maximum Bid Power", "The maximum bid power is 7.0 MW."),
    ],
)
async def test_fixture_accepts_clear_maximum_bid_variants(
    identity: str, kind: str, description: str
) -> None:
    payload = _response(
        [_candidate(constraint_id=identity, constraint_type=kind, description=description)]
    )
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))
    constraint = (await _verify(_synthetic_settings(), transport=transport)).constraint
    assert constraint.constraint_id == identity
    assert constraint.constraint_type == kind
    assert constraint.description == description
    assert constraint.maximum_value == 7.0
    assert len(transport.requests) == 1
    assert transport.closed


@pytest.mark.parametrize(
    ("field", "malformed"),
    [
        pytest.param("input_tokens", _USAGE_SENTINEL, id="nonnumeric-string"),
        pytest.param("total_tokens", -1, id="negative-int"),
        pytest.param("output_tokens", True, id="bool-true"),
        pytest.param("total_tokens", False, id="bool-false"),
        pytest.param("output_tokens", 2.5, id="fractional"),
    ],
)
async def test_public_report_suppresses_malformed_usage(
    field: str,
    malformed: object,
    recwarn: pytest.WarningsRecorder,
    caplog: pytest.LogCaptureFixture,
) -> None:
    payload = _response(
        [_candidate()],
        usage_changes={field: malformed},
    )
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))

    verified = await _verify(_synthetic_settings(), transport=transport)
    report = verified.report()

    expected: dict[str, int | None] = {"input_tokens": 90, "output_tokens": 80, "total_tokens": 170}
    expected[field] = None
    assert {name: report[name] for name in expected} == expected
    assert _USAGE_SENTINEL not in json.dumps(report) + caplog.text
    assert not [
        warning
        for warning in recwarn
        if str(warning.message).startswith("Pydantic serializer warnings:")
    ]
    assert len(transport.requests) == 1
    assert transport.closed


async def test_public_report_preserves_nonnegative_usage_and_allows_missing_count() -> None:
    payload = _response([_candidate()])
    payload["usage"] = {"input_tokens": 0, "output_tokens": 75}
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))

    report = (await _verify(_synthetic_settings(), transport=transport)).report()

    assert type(report["input_tokens"]) is int and report["input_tokens"] == 0
    assert type(report["output_tokens"]) is int and report["output_tokens"] == 75
    assert report["total_tokens"] is None
    assert transport.closed


@pytest.mark.parametrize(
    ("method", "url"),
    [
        ("GET", _ENDPOINT),
        ("POST", "http://api.openai.com/v1/responses"),
        ("POST", "https://unexpected.example/v1/responses"),
        ("POST", f"{_BASE_URL}/embeddings"),
        ("POST", f"{_ENDPOINT}?extra=parameter"),
    ],
)
async def test_request_guard_blocks_before_transport(method: str, url: str) -> None:
    transport = _MockTransport(lambda _: httpx2.Response(200))
    guard = _OneRequest()
    async with httpx2.AsyncClient(
        transport=transport, event_hooks={"request": [guard]}, follow_redirects=False
    ) as http:
        with pytest.raises(_VerificationError, match="^unexpected_request$"):
            await http.request(method, url)
    assert guard.attempts == 0
    assert transport.requests == []
    assert transport.closed


async def test_request_guard_blocks_second_attempt_before_transport() -> None:
    transport = _MockTransport(lambda _: httpx2.Response(200))
    guard = _OneRequest()
    async with httpx2.AsyncClient(
        transport=transport, event_hooks={"request": [guard]}, follow_redirects=False
    ) as http:
        await http.post(_ENDPOINT)
        with pytest.raises(_VerificationError, match="^request_budget_exhausted$"):
            await http.post(_ENDPOINT)
    assert guard.attempts == len(transport.requests) == 1
    assert transport.closed


@pytest.mark.parametrize(
    ("payload", "category"),
    [
        (
            _response([], content=[{"type": "refusal", "refusal": _SENTINEL}]),
            "response_refusal",
        ),
        ({**_response([]), "output": []}, "missing_parsed_output"),
        (
            _response(
                [], content=[{"type": "output_text", "text": '{"constraints":[', "annotations": []}]
            ),
            "invalid_structured_output",
        ),
        (_response([]), "unexpected_constraint_count"),
        (_response([_candidate(), _candidate()]), "unexpected_constraint_count"),
        (_response([_candidate(source_document_id="invented")]), "unexpected_evidence"),
        (_response([_candidate(evidence_chunk_ids=["invented"])]), "unexpected_evidence"),
        (_response([_candidate(evidence_chunk_ids=[_CHUNK_ID, _CHUNK_ID])]), "unexpected_evidence"),
        (_response([_candidate(maximum_value=8)]), "unexpected_constraint"),
        (_response([_candidate(unit="kW")]), "unexpected_constraint"),
        (_response([_candidate(effective_from="2030-02-01")]), "unexpected_constraint"),
        (
            _response([_candidate(description="The maximum reserve power is 7 MW.")]),
            "unexpected_constraint",
        ),
        (
            _response([_candidate(description="The maximum accepted bid power is 8 MW.")]),
            "unexpected_constraint",
        ),
    ],
)
async def test_sdk_rejects_unacceptable_structured_output(
    payload: dict[str, object], category: str
) -> None:
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))
    with pytest.raises(_VerificationError, match=f"^{category}$"):
        await _verify(_synthetic_settings(), transport=transport)
    assert len(transport.requests) == 1
    assert transport.closed


async def test_completed_response_rejects_multiple_structured_outputs() -> None:
    part: dict[str, object] = {
        "type": "output_text",
        "text": json.dumps({"constraints": [_candidate()]}),
        "annotations": [],
    }
    payload = _response([], content=[part, part])
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))
    with pytest.raises(_VerificationError, match="^unexpected_parsed_output_count$"):
        await _verify(_synthetic_settings(), transport=transport)
    assert len(transport.requests) == 1
    assert transport.closed


@pytest.mark.parametrize(
    ("status", "category"),
    [
        (307, "provider_status_error"),
        (401, "provider_authentication"),
        (429, "provider_rate_limited"),
        (500, "provider_server_error"),
    ],
)
async def test_sdk_status_failure_does_not_retry_redirect_or_log_secrets(
    status: int, category: str, caplog: pytest.LogCaptureFixture
) -> None:
    def respond(_: httpx2.Request) -> httpx2.Response:
        logging.getLogger("openai").error("synthetic credential %s", _SENTINEL)
        return httpx2.Response(
            status,
            headers={"Location": "https://unexpected.example/v1/responses"},
            json={"error": {"message": _SENTINEL, "type": "synthetic"}},
        )

    transport = _MockTransport(respond)
    with pytest.raises(_VerificationError, match=f"^{category}$") as failure:
        await _verify(_synthetic_settings(), transport=transport)
    assert failure.value.__cause__ is None
    assert failure.value.__context__ is None
    assert _SENTINEL not in str(failure.value) + caplog.text
    assert len(transport.requests) == 1
    assert transport.closed


async def test_sdk_timeout_does_not_retry_and_closes_transport() -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout(_SENTINEL, request=request)

    transport = _MockTransport(respond)
    with pytest.raises(_VerificationError, match="^provider_timeout$"):
        await _verify(_synthetic_settings(), transport=transport)
    assert len(transport.requests) == 1
    assert transport.closed


async def test_overall_deadline_cancels_request_and_closes_transport() -> None:
    async def respond(_: httpx2.Request) -> httpx2.Response:
        await asyncio.Event().wait()
        raise AssertionError("the deadline should cancel the pending request")

    transport = _MockTransport(respond)
    with pytest.raises(_VerificationError, match="^overall_deadline$"):
        await _verify(_synthetic_settings(), transport=transport, deadline=0.1)
    assert len(transport.requests) == 1
    assert transport.closed


async def test_external_cancellation_closes_transport() -> None:
    entered = asyncio.Event()

    async def respond(_: httpx2.Request) -> httpx2.Response:
        entered.set()
        await asyncio.Event().wait()
        raise AssertionError("the caller should cancel the pending request")

    transport = _MockTransport(respond)
    async with asyncio.timeout(5):
        task = asyncio.create_task(_verify(_synthetic_settings(), transport=transport))
        try:
            await entered.wait()
        finally:
            task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert len(transport.requests) == 1
    assert transport.closed


@pytest.mark.parametrize(
    ("changes", "mismatch"),
    [
        ({"effective_from": "2030-01-02"}, "effective_start_mismatch"),
        ({"effective_to": "2030-01-02"}, "unexpected_end_date"),
        ({"minimum_value": 1}, "unexpected_minimum"),
        ({"maximum_value": -7}, "incorrect_maximum"),
        ({"unit": "kW"}, "incorrect_unit"),
        ({"currency": "USD"}, "unexpected_currency"),
        ({"constraint_id": "CM-2"}, "rule_identity_mismatch"),
        ({"constraint_id": "CM-10"}, "rule_identity_mismatch"),
        ({"constraint_id": "CM-11"}, "rule_identity_mismatch"),
        ({"constraint_id": "unrelated_rule_CM-1"}, "rule_identity_mismatch"),
        ({"constraint_id": "CM-1_CM-2"}, "rule_identity_mismatch"),
        ({"constraint_id": "CM-1-max-bid-power"}, "rule_identity_mismatch"),
        ({"constraint_id": "constraint_1"}, "rule_identity_mismatch"),
        ({"constraint_id": "CM\u20111"}, "rule_identity_mismatch"),
        ({"constraint_type": "minimum_bid_power"}, "constraint_type_mismatch"),
        ({"description": "There is no maximum bid of 7 MW."}, "description_mismatch"),
        ({"description": "Maximum accepted bid power: 7 MW."}, "description_mismatch"),
        (
            {"description": "The maximum accepted bid power is 7 MW, effective January 1, 2030."},
            "description_mismatch",
        ),
        ({"constraint_type": "maximum_bid_power_limit"}, "constraint_type_mismatch"),
    ],
    ids=[
        "effective-start",
        "end-date",
        "minimum",
        "maximum",
        "unit",
        "currency",
        "identity",
        "identity-cm-10",
        "identity-cm-11",
        "identity-unrelated-prefix",
        "identity-conflicting-rules",
        "identity-constraint-suffix",
        "identity-generic-label",
        "identity-unicode-dash",
        "type",
        "description",
        "colon-description",
        "long-date-description",
        "additional-type",
    ],
)
async def test_semantic_diagnostic_identifies_only_the_mismatched_field(
    changes: dict[str, object], mismatch: str
) -> None:
    payload = _response([_candidate(**changes)])
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))

    with pytest.raises(_VerificationError, match="^unexpected_constraint$") as failure:
        await _verify(_synthetic_settings(), transport=transport)

    diagnostic = failure.value.diagnostic
    assert diagnostic is not None
    assert diagnostic.report() == {
        "model": _MODEL,
        "requests_attempted": 1,
        "completion": "completed",
        "semantic_validation": "failed",
        "semantic_mismatches": (mismatch,),
        "input_tokens": 90,
        "output_tokens": 80,
        "total_tokens": 170,
        "evidence_validated": True,
        "canonical_conversion": "not_reached",
        "client_cleanup": "closed",
    }
    assert len(transport.requests) == 1
    assert transport.closed


async def test_semantic_diagnostic_reports_all_nine_mismatches_in_order() -> None:
    candidate = _candidate(
        description="The maximum accepted bid power is 8 MW.",
        currency="USD",
        constraint_type="minimum_bid_power",
        unit="kW",
        maximum_value=8,
        minimum_value=1,
        effective_to="2030-01-03",
        constraint_id="CM-2",
        effective_from="2030-01-02",
    )
    transport = _MockTransport(lambda _: httpx2.Response(200, json=_response([candidate])))

    with pytest.raises(_VerificationError, match="^unexpected_constraint$") as failure:
        await _verify(_synthetic_settings(), transport=transport)

    diagnostic = failure.value.diagnostic
    assert diagnostic is not None
    assert diagnostic.report()["semantic_mismatches"] == (
        "effective_start_mismatch",
        "unexpected_end_date",
        "unexpected_minimum",
        "incorrect_maximum",
        "incorrect_unit",
        "unexpected_currency",
        "rule_identity_mismatch",
        "constraint_type_mismatch",
        "description_mismatch",
    )
    assert len(transport.requests) == 1
    assert transport.closed


@pytest.mark.parametrize(
    ("payload", "category"),
    [
        (_response([], content=[{"type": "refusal", "refusal": _SENTINEL}]), "response_refusal"),
        (_response([_candidate()], status="incomplete"), "response_incomplete"),
        ({**_response([]), "output": []}, "missing_parsed_output"),
        (_response([_candidate(), _candidate()]), "unexpected_constraint_count"),
        (_response([_candidate(source_document_id="unrelated")]), "unexpected_evidence"),
        (_response([_candidate(evidence_chunk_ids=["unrelated"])]), "unexpected_evidence"),
    ],
)
async def test_semantic_diagnostic_is_absent_when_an_earlier_gate_fails(
    payload: dict[str, object], category: str
) -> None:
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))

    with pytest.raises(_VerificationError, match=f"^{category}$") as failure:
        await _verify(_synthetic_settings(), transport=transport)

    assert failure.value.diagnostic is None
    assert len(transport.requests) == 1
    assert transport.closed


@pytest.mark.parametrize("field", ["input_tokens", "output_tokens", "total_tokens"])
@pytest.mark.parametrize(
    ("wire_value", "expected"),
    [(None, None), (-1, None), (True, None), (2.5, None), (_USAGE_SENTINEL, None), (0, 0)],
    ids=["missing", "negative", "boolean", "fractional", "string", "zero"],
)
async def test_semantic_diagnostic_sanitizes_each_usage_count(
    field: str, wire_value: object, expected: int | None, recwarn: pytest.WarningsRecorder
) -> None:
    payload = _response([_candidate(maximum_value=8)], usage_changes={field: wire_value})
    if wire_value is None:
        usage = payload["usage"]
        assert isinstance(usage, dict)
        del usage[field]
    transport = _MockTransport(lambda _: httpx2.Response(200, json=payload))

    with pytest.raises(_VerificationError, match="^unexpected_constraint$") as failure:
        await _verify(_synthetic_settings(), transport=transport)

    diagnostic = failure.value.diagnostic
    assert diagnostic is not None
    report = diagnostic.report()
    expected_counts = {"input_tokens": 90, "output_tokens": 80, "total_tokens": 170}
    assert {name: report[name] for name in expected_counts} == {**expected_counts, field: expected}
    assert report[field] is None or type(report[field]) is int
    assert _USAGE_SENTINEL not in json.dumps(report) + str(failure.value)
    assert not [
        warning for warning in recwarn if "Pydantic serializer warnings:" in str(warning.message)
    ]


async def test_semantic_diagnostic_reports_missing_usage_and_failed_cleanup() -> None:
    class FailingCleanupTransport(_MockTransport):
        async def aclose(self) -> None:
            await super().aclose()
            raise RuntimeError(_SENTINEL)

    payload = {**_response([_candidate(unit="kW")]), "usage": None}
    transport = FailingCleanupTransport(lambda _: httpx2.Response(200, json=payload))

    with pytest.raises(_VerificationError, match="^unexpected_constraint$") as failure:
        await _verify(_synthetic_settings(), transport=transport)

    diagnostic = failure.value.diagnostic
    assert diagnostic is not None
    report = diagnostic.report()
    assert report["semantic_mismatches"] == ("incorrect_unit",)
    assert report["client_cleanup"] == "failed"
    assert report["requests_attempted"] == len(transport.requests) == 1
    assert report["input_tokens"] is report["output_tokens"] is report["total_tokens"] is None
    assert failure.value.__cause__ is None
    assert failure.value.__context__ is None
    assert _SENTINEL not in json.dumps(report) + str(failure.value)


async def test_semantic_diagnostic_is_safe_at_the_pytest_failure_boundary(
    request: pytest.FixtureRequest,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    recwarn: pytest.WarningsRecorder,
) -> None:
    payload = _response(
        [_candidate(constraint_id=_SENTINEL, description=_SENTINEL, maximum_value=8)],
        usage_changes={"output_tokens": _USAGE_SENTINEL},
    )

    def respond(_: httpx2.Request) -> httpx2.Response:
        logging.getLogger("openai").warning("synthetic untrusted value %s", _SENTINEL)
        return httpx2.Response(200, json=payload)

    transport = _MockTransport(respond)
    verify = _verify

    async def verify_with_transport(settings: OpenAISettings) -> _Verified:
        return await verify(settings, transport=transport)

    with (
        patch(f"{__name__}._live_settings", return_value=_synthetic_settings()),
        patch(f"{__name__}._verify", new=verify_with_transport),
        pytest.raises(pytest.fail.Exception, match="^unexpected_constraint$") as failure,
    ):
        await test_live_openai_regulatory_inference(request)

    output = capsys.readouterr()
    assert json.loads(output.out) == {
        "model": _MODEL,
        "requests_attempted": 1,
        "completion": "completed",
        "semantic_validation": "failed",
        "semantic_mismatches": [
            "incorrect_maximum",
            "rule_identity_mismatch",
            "description_mismatch",
        ],
        "input_tokens": 90,
        "output_tokens": None,
        "total_tokens": 170,
        "evidence_validated": True,
        "canonical_conversion": "not_reached",
        "client_cleanup": "closed",
    }
    assert output.err == ""
    assert failure.value.pytrace is False
    assert failure.value.__cause__ is None
    assert failure.value.__context__ is None
    public_output = output.out + output.err + caplog.text + str(failure.value)
    assert _SENTINEL not in public_output
    assert _USAGE_SENTINEL not in public_output
    assert "resp_synthetic" not in public_output
    assert not [
        warning for warning in recwarn if "Pydantic serializer warnings:" in str(warning.message)
    ]
    assert len(transport.requests) == 1
    assert transport.closed
