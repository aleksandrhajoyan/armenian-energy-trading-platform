"""Offline unit tests for the OpenAI regulatory-constraint inference adapter.

SDK-backed tests use in-memory HTTP transport and a synthetic key.
"""

from __future__ import annotations

import inspect
import json
from dataclasses import dataclass, field
from datetime import date
from types import SimpleNamespace
from typing import Any, cast

import httpx2
import pytest
from openai import APIConnectionError, AsyncOpenAI, OpenAIError
from pydantic import ValidationError

from energy_trading.application.errors import DependencyUnavailableError
from energy_trading.application.ports.document_extraction import ExtractedDocumentChunk
from energy_trading.application.ports.regulatory_constraint_inference import (
    RegulatoryConstraintInferencePort,
)
from energy_trading.domain.models.regulatory import RegulatoryConstraint
from energy_trading.infrastructure.regulatory.openai_constraint_inference import (
    _INFERENCE_INSTRUCTIONS,
    OpenAIRegulatoryConstraintInferenceAdapter,
    _ProviderConstraintCandidate,
    _ProviderInferenceEnvelope,
)

_MODEL = "gpt-4.1-mini"
_UNAVAILABLE_MESSAGE = "Regulatory constraint inference is unavailable."
_PROVIDER_LEAK = "sk-test-leak Confidential synthetic license clause."
_CHUNK_TEXT_SENTINEL = "Synthetic licensed upper bound SENTINEL_CHUNK_BODY remains verbatim."
_CHUNK_ID = "chunk-alpha"
_DOCUMENT_ID = "doc-synthetic-1"


@dataclass
class _FakeResponses:
    """Test-only Responses resource. Not a production OpenAI client."""

    parse_calls: list[dict[str, object]] = field(default_factory=list)
    error: BaseException | None = None
    response: object | None = None

    async def parse(self, **kwargs: object) -> object:
        self.parse_calls.append(kwargs)
        if self.error is not None:
            raise self.error
        assert self.response is not None
        return self.response


@dataclass
class _RecordingEndpoint:
    create_calls: list[dict[str, object]] = field(default_factory=list)
    parse_calls: list[dict[str, object]] = field(default_factory=list)

    async def create(self, **kwargs: object) -> object:
        self.create_calls.append(kwargs)
        raise AssertionError("non-responses OpenAI resource must not be called")

    async def parse(self, **kwargs: object) -> object:
        self.parse_calls.append(kwargs)
        raise AssertionError("non-responses OpenAI resource must not be called")


@dataclass
class _FakeOpenAIClient:
    """Structural fake for the injected ``AsyncOpenAI`` Responses surface."""

    responses: _FakeResponses = field(default_factory=_FakeResponses)
    embeddings: _RecordingEndpoint = field(default_factory=_RecordingEndpoint)
    chat: _RecordingEndpoint = field(default_factory=_RecordingEndpoint)
    completions: _RecordingEndpoint = field(default_factory=_RecordingEndpoint)


def _chunk(**overrides: object) -> ExtractedDocumentChunk:
    values: dict[str, object] = {
        "document_id": _DOCUMENT_ID,
        "chunk_id": _CHUNK_ID,
        "ordinal": 0,
        "text": _CHUNK_TEXT_SENTINEL,
        "page_number": 1,
    }
    values.update(overrides)
    return ExtractedDocumentChunk(**values)  # type: ignore[arg-type]


def _candidate(**overrides: object) -> _ProviderConstraintCandidate:
    values: dict[str, object] = {
        "constraint_id": "synthetic-limit-1",
        "constraint_type": "capacity_limit",
        "description": "Synthetic licensed upper bound from supplied chunk.",
        "effective_from": date(2026, 6, 1),
        "evidence_chunk_ids": (_CHUNK_ID,),
        "maximum_value": 12.5,
        "unit": "MW",
        "source_document_id": _DOCUMENT_ID,
    }
    values.update(overrides)
    return _ProviderConstraintCandidate.model_validate(values)


def _envelope(
    constraints: tuple[_ProviderConstraintCandidate, ...] = (),
) -> _ProviderInferenceEnvelope:
    return _ProviderInferenceEnvelope(constraints=constraints)


def _parsed_response(
    envelope: _ProviderInferenceEnvelope,
    *,
    output: object | None = None,
) -> object:
    namespace = SimpleNamespace(status="completed", output_parsed=envelope)
    if output is not None:
        namespace.output = output
    return namespace


def _adapter(
    client: _FakeOpenAIClient,
    *,
    model: str = _MODEL,
) -> OpenAIRegulatoryConstraintInferenceAdapter:
    return OpenAIRegulatoryConstraintInferenceAdapter(
        client=cast(Any, client),
        model=model,
    )


def test_adapter_does_not_inherit_the_application_port() -> None:
    assert (
        RegulatoryConstraintInferencePort not in OpenAIRegulatoryConstraintInferenceAdapter.__mro__
    )


def test_adapter_structurally_satisfies_inference_port() -> None:
    adapter = _adapter(_FakeOpenAIClient())
    port: RegulatoryConstraintInferencePort = adapter
    assert inspect.iscoroutinefunction(port.infer)
    signature = inspect.signature(OpenAIRegulatoryConstraintInferenceAdapter.infer)
    assert list(signature.parameters) == ["self", "chunks"]
    assert signature.parameters["chunks"].kind is inspect.Parameter.KEYWORD_ONLY
    assert signature.return_annotation in {
        tuple[RegulatoryConstraint, ...],
        "tuple[RegulatoryConstraint, ...]",
    }


def test_constructor_is_keyword_only_client_and_model() -> None:
    signature = inspect.signature(OpenAIRegulatoryConstraintInferenceAdapter.__init__)
    assert tuple(signature.parameters) == ("self", "client", "model")
    assert signature.parameters["client"].kind is inspect.Parameter.KEYWORD_ONLY
    assert signature.parameters["model"].kind is inspect.Parameter.KEYWORD_ONLY


def test_constructor_does_not_require_an_api_key() -> None:
    client = _FakeOpenAIClient()
    adapter = _adapter(client)
    assert adapter._client is client
    assert adapter._model is _MODEL
    assert not hasattr(adapter, "api_key")


async def test_empty_chunks_return_empty_tuple_without_provider_call() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = _parsed_response(_envelope((_candidate(),)))
    adapter = _adapter(client)

    result = await adapter.infer(chunks=())

    assert result == ()
    assert client.responses.parse_calls == []
    assert client.embeddings.parse_calls == []
    assert client.embeddings.create_calls == []
    assert client.chat.create_calls == []
    assert client.completions.create_calls == []


async def test_non_empty_input_invokes_structured_output_once() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = _parsed_response(_envelope((_candidate(),)))
    adapter = _adapter(client)
    chunks = (_chunk(),)

    result = await adapter.infer(chunks=chunks)

    assert len(client.responses.parse_calls) == 1
    call = client.responses.parse_calls[0]
    assert call["model"] is _MODEL
    assert call["instructions"] is _INFERENCE_INSTRUCTIONS
    assert call["text_format"] is _ProviderInferenceEnvelope
    assert call["input"] == (
        f"chunk_id: {_CHUNK_ID}\n"
        f"document_id: {_DOCUMENT_ID}\n"
        f"ordinal: 0\n"
        f"text:\n{_CHUNK_TEXT_SENTINEL}"
    )
    assert _CHUNK_TEXT_SENTINEL in str(call["input"])
    assert client.embeddings.parse_calls == []
    assert client.embeddings.create_calls == []
    assert client.chat.create_calls == []
    assert client.completions.create_calls == []
    assert isinstance(result, tuple)
    assert len(result) == 1
    assert type(result[0]) is RegulatoryConstraint
    assert type(result[0]).__module__ == RegulatoryConstraint.__module__


async def test_model_string_is_forwarded_unchanged() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = _parsed_response(_envelope((_candidate(),)))
    model = "  custom-inference-model  "
    adapter = _adapter(client, model=model)

    await adapter.infer(chunks=(_chunk(),))

    assert client.responses.parse_calls[0]["model"] is model


async def test_chunk_text_and_identities_are_deterministic_and_unmutated() -> None:
    client = _FakeOpenAIClient()
    first = _chunk()
    second = _chunk(chunk_id="chunk-beta", ordinal=1, text="Second synthetic clause body.")
    client.responses.response = _parsed_response(
        _envelope(
            (
                _candidate(),
                _candidate(
                    constraint_id="synthetic-limit-2",
                    evidence_chunk_ids=("chunk-beta",),
                ),
            )
        )
    )
    adapter = _adapter(client)

    await adapter.infer(chunks=(first, second))

    provider_input = client.responses.parse_calls[0]["input"]
    assert isinstance(provider_input, str)
    assert provider_input.index(_CHUNK_ID) < provider_input.index("chunk-beta")
    assert first.text in provider_input
    assert second.text in provider_input
    assert provider_input.count(first.text) == 1
    rebuilt_first = (
        f"chunk_id: {first.chunk_id}\n"
        f"document_id: {first.document_id}\n"
        f"ordinal: {first.ordinal}\n"
        f"text:\n{first.text}"
    )
    rebuilt_second = (
        f"chunk_id: {second.chunk_id}\n"
        f"document_id: {second.document_id}\n"
        f"ordinal: {second.ordinal}\n"
        f"text:\n{second.text}"
    )
    assert provider_input == f"{rebuilt_first}\n\n{rebuilt_second}"
    assert first.text in rebuilt_first
    assert second.text in rebuilt_second


async def test_one_valid_candidate_becomes_one_canonical_constraint() -> None:
    client = _FakeOpenAIClient()
    candidate = _candidate()
    client.responses.response = _parsed_response(_envelope((candidate,)))
    adapter = _adapter(client)

    result = await adapter.infer(chunks=(_chunk(),))

    assert len(result) == 1
    constraint = result[0]
    assert isinstance(constraint, RegulatoryConstraint)
    assert constraint.constraint_id == "synthetic-limit-1"
    assert constraint.constraint_type == "capacity_limit"
    assert constraint.description == "Synthetic licensed upper bound from supplied chunk."
    assert constraint.effective_from == date(2026, 6, 1)
    assert constraint.effective_to is None
    assert constraint.minimum_value is None
    assert constraint.maximum_value == 12.5
    assert constraint.unit == "MW"
    assert constraint.currency is None
    assert constraint.source_document_id == _DOCUMENT_ID
    assert not hasattr(constraint, "evidence_chunk_ids")


async def test_multiple_valid_candidates_preserve_order() -> None:
    client = _FakeOpenAIClient()
    first = _candidate(constraint_id="synthetic-limit-1")
    second = _candidate(
        constraint_id="synthetic-limit-2",
        constraint_type="license_window",
        description="Synthetic effective window from supplied chunk.",
        maximum_value=None,
        unit=None,
    )
    client.responses.response = _parsed_response(_envelope((first, second)))
    adapter = _adapter(client)

    result = await adapter.infer(chunks=(_chunk(),))

    assert [item.constraint_id for item in result] == [
        "synthetic-limit-1",
        "synthetic-limit-2",
    ]
    assert all(isinstance(item, RegulatoryConstraint) for item in result)


async def test_empty_provider_constraint_collection_returns_empty_tuple() -> None:
    message = _sdk_message(_sdk_output_text(), status="completed")
    requests: list[httpx2.Request] = []

    result = await _infer_with_sdk(_sdk_response(message, status="completed"), requests)

    assert result == ()
    assert len(requests) == 1


async def test_evidence_references_to_supplied_chunks_succeed() -> None:
    client = _FakeOpenAIClient()
    chunks = (
        _chunk(),
        _chunk(chunk_id="chunk-beta", ordinal=1, text="Second synthetic clause body."),
    )
    client.responses.response = _parsed_response(
        _envelope((_candidate(evidence_chunk_ids=(_CHUNK_ID, "chunk-beta")),))
    )
    adapter = _adapter(client)

    result = await adapter.infer(chunks=chunks)

    assert len(result) == 1
    assert result[0].constraint_id == "synthetic-limit-1"


@pytest.mark.parametrize(
    "evidence",
    [
        pytest.param(("chunk-unknown",), id="unknown-only"),
        pytest.param((_CHUNK_ID, "chunk-unknown"), id="mixed-known-and-unknown"),
        pytest.param((_CHUNK_ID.upper(),), id="citation-case-differs"),
    ],
)
async def test_unknown_evidence_chunk_id_fails_closed(evidence: tuple[str, ...]) -> None:
    client = _FakeOpenAIClient()
    client.responses.response = _parsed_response(
        _envelope((_candidate(evidence_chunk_ids=evidence),))
    )
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert "chunk-unknown" not in caught.value.message
    assert _CHUNK_ID not in caught.value.message
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message


async def test_invalid_canonical_field_values_fail_closed() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = _parsed_response(_envelope((_candidate(currency="usd"),)))
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert "usd" not in caught.value.message
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message


async def test_invalid_canonical_window_fails_closed() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = _parsed_response(
        _envelope(
            (
                _candidate(
                    effective_from=date(2026, 6, 1),
                    effective_to=date(2026, 5, 1),
                ),
            )
        )
    )
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert "2026" not in caught.value.message


async def test_missing_parsed_output_fails_closed() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = SimpleNamespace(status="completed")
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message
    assert client.responses.parse_calls


async def test_unusable_parsed_output_fails_closed() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = SimpleNamespace(status="completed", output_parsed="not-an-envelope")
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert "not-an-envelope" not in caught.value.message
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message


async def test_provider_refusal_fails_closed() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = SimpleNamespace(
        status="completed",
        output_parsed=None,
        output=[
            SimpleNamespace(
                type="message",
                status="completed",
                content=[SimpleNamespace(type="refusal", refusal=_PROVIDER_LEAK)],
            )
        ],
    )
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert _PROVIDER_LEAK not in caught.value.message
    assert "sk-test-leak" not in caught.value.message
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message


async def test_openai_sdk_failure_becomes_sanitized_dependency_unavailable() -> None:
    client = _FakeOpenAIClient()
    client.responses.error = OpenAIError(_PROVIDER_LEAK)
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert type(caught.value) is DependencyUnavailableError
    assert not isinstance(caught.value, OpenAIError)
    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message
    assert "SENTINEL_CHUNK_BODY" not in caught.value.message
    assert "sk-test-leak" not in caught.value.message
    assert _PROVIDER_LEAK not in caught.value.message
    assert isinstance(caught.value.__cause__, OpenAIError)
    assert client.responses.parse_calls[0]["model"] is _MODEL


async def test_openai_connection_error_is_translated() -> None:
    client = _FakeOpenAIClient()
    client.responses.error = APIConnectionError(request=None)  # type: ignore[arg-type]
    adapter = _adapter(client)

    with pytest.raises(DependencyUnavailableError, match=_UNAVAILABLE_MESSAGE) as caught:
        await adapter.infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message
    assert isinstance(caught.value.__cause__, APIConnectionError)
    assert not isinstance(caught.value, APIConnectionError)


async def test_returned_values_are_not_provider_objects() -> None:
    client = _FakeOpenAIClient()
    envelope = _envelope((_candidate(),))
    client.responses.response = _parsed_response(envelope)
    adapter = _adapter(client)

    result = await adapter.infer(chunks=(_chunk(),))

    assert result != (envelope,)
    assert result[0] is not envelope
    assert type(result[0]) is RegulatoryConstraint
    assert type(result[0]) is not _ProviderConstraintCandidate
    assert type(result[0]) is not _ProviderInferenceEnvelope
    assert not isinstance(result[0], SimpleNamespace)


def _sdk_output_text(*candidates: _ProviderConstraintCandidate) -> dict[str, object]:
    return {
        "type": "output_text",
        "text": _envelope(candidates).model_dump_json(),
        "annotations": [],
    }


def _sdk_message(
    *parts: dict[str, object], message_id: str = "msg_synthetic", **fields: object
) -> dict[str, object]:
    return {
        "type": "message",
        "id": message_id,
        "role": "assistant",
        "content": list(parts),
        **fields,
    }


def _sdk_response(*output: dict[str, object], **fields: object) -> dict[str, object]:
    return {
        "id": "resp_synthetic",
        "object": "response",
        "created_at": 0,
        "model": _MODEL,
        "output": list(output),
        "parallel_tool_calls": False,
        "tool_choice": "none",
        "tools": [],
        "usage": {
            "input_tokens": 10,
            "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens": 5,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 15,
        },
        **fields,
    }


async def _infer_with_sdk(
    payload: dict[str, object],
    requests: list[httpx2.Request],
    *,
    chunks: tuple[ExtractedDocumentChunk, ...] | None = None,
) -> tuple[RegulatoryConstraint, ...]:
    def respond(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert request.method == "POST"
        assert str(request.url) == "https://regulatory.test/v1/responses"
        return httpx2.Response(200, json=payload)

    async with (
        httpx2.AsyncClient(transport=httpx2.MockTransport(respond), trust_env=False) as http,
        AsyncOpenAI(
            api_key="synthetic-offline-key",
            base_url="https://regulatory.test/v1",
            max_retries=0,
            http_client=http,
        ) as client,
    ):
        adapter = OpenAIRegulatoryConstraintInferenceAdapter(client=client, model=_MODEL)
        return await adapter.infer(chunks=(_chunk(),) if chunks is None else chunks)


async def _assert_sdk_response_unavailable(
    payload: dict[str, object],
) -> DependencyUnavailableError:
    requests: list[httpx2.Request] = []
    with pytest.raises(DependencyUnavailableError) as caught:
        await _infer_with_sdk(payload, requests)

    assert len(requests) == 1
    assert caught.value.code == "dependency_unavailable"
    assert str(caught.value) == _UNAVAILABLE_MESSAGE
    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert _PROVIDER_LEAK not in caught.value.message
    assert _CHUNK_TEXT_SENTINEL not in caught.value.message
    return caught.value


@pytest.mark.parametrize(
    ("second_chunk_id", "evidence", "source", "expected_source"),
    [
        pytest.param(_CHUNK_ID, (_CHUNK_ID,), "doc-other", "doc-other", id="shared-id-with-source"),
        pytest.param(_CHUNK_ID, (_CHUNK_ID,), None, None, id="shared-id-with-null-source"),
        pytest.param("chunk-beta", (_CHUNK_ID,), None, None, id="null-source"),
        pytest.param(
            "chunk-beta",
            (_CHUNK_ID, "chunk-beta"),
            "doc-other",
            "doc-other",
            id="cross-document-with-source",
        ),
        pytest.param(
            "chunk-beta",
            (_CHUNK_ID, "chunk-beta"),
            None,
            None,
            id="cross-document-with-null-source",
        ),
        pytest.param(
            "chunk-beta", (_CHUNK_ID, _CHUNK_ID), _DOCUMENT_ID, _DOCUMENT_ID, id="repeated-evidence"
        ),
        pytest.param(
            "chunk-beta",
            (f" {_CHUNK_ID} ",),
            f" {_DOCUMENT_ID} ",
            _DOCUMENT_ID,
            id="trimmed-identifiers",
        ),
    ],
)
async def test_sdk_accepts_compatible_source_evidence(
    second_chunk_id: str,
    evidence: tuple[str, ...],
    source: str | None,
    expected_source: str | None,
) -> None:
    candidate = _candidate(evidence_chunk_ids=evidence, source_document_id=source)
    message = _sdk_message(_sdk_output_text(candidate), status="completed")
    requests: list[httpx2.Request] = []

    (constraint,) = await _infer_with_sdk(
        _sdk_response(message, status="completed"),
        requests,
        chunks=(_chunk(), _chunk(document_id="doc-other", chunk_id=second_chunk_id, ordinal=1)),
    )

    assert constraint.source_document_id == expected_source
    assert len(requests) == 1


async def test_candidate_with_omitted_source_preserves_none() -> None:
    client = _FakeOpenAIClient()
    candidate = _ProviderConstraintCandidate.model_validate(
        _candidate().model_dump(exclude={"source_document_id"})
    )
    client.responses.response = _parsed_response(_envelope((candidate,)))

    (constraint,) = await _adapter(client).infer(chunks=(_chunk(),))

    assert constraint.source_document_id is None


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("doc-not-retrieved", id="absent-from-retrieval"),
        pytest.param("doc-other", id="retrieved-but-uncited"),
        pytest.param(_DOCUMENT_ID.upper(), id="source-case-differs"),
    ],
)
async def test_sdk_rejects_source_without_matching_evidence(source: str) -> None:
    candidate = _candidate(source_document_id=source, description=_PROVIDER_LEAK)
    message = _sdk_message(_sdk_output_text(candidate), status="completed")
    requests: list[httpx2.Request] = []

    with pytest.raises(DependencyUnavailableError) as caught:
        await _infer_with_sdk(
            _sdk_response(message, status="completed"),
            requests,
            chunks=(_chunk(), _chunk(document_id="doc-other", chunk_id="chunk-beta", ordinal=1)),
        )

    assert caught.value.code == "dependency_unavailable"
    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert str(caught.value) == _UNAVAILABLE_MESSAGE
    assert len(requests) == 1


@pytest.mark.parametrize(
    "first_citation",
    [
        pytest.param(_CHUNK_ID, id="valid-first-candidate"),
        pytest.param("chunk-beta", id="earlier-candidate-cites-declared-source"),
    ],
)
async def test_sdk_rejects_envelope_with_inconsistent_later_candidate(first_citation: str) -> None:
    first = _candidate(
        evidence_chunk_ids=(first_citation,),
        source_document_id=_DOCUMENT_ID if first_citation == _CHUNK_ID else "doc-other",
    )
    second = _candidate(constraint_id="synthetic-limit-2", source_document_id="doc-other")
    message = _sdk_message(_sdk_output_text(first, second), status="completed")
    requests: list[httpx2.Request] = []

    with pytest.raises(DependencyUnavailableError) as caught:
        await _infer_with_sdk(
            _sdk_response(message, status="completed"),
            requests,
            chunks=(_chunk(), _chunk(document_id="doc-other", chunk_id="chunk-beta", ordinal=1)),
        )

    assert caught.value.message == _UNAVAILABLE_MESSAGE
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("fields", "populated"),
    [
        pytest.param({"status": "incomplete"}, True, id="incomplete-populated"),
        pytest.param({"status": "incomplete"}, False, id="incomplete-empty"),
        pytest.param(
            {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}},
            True,
            id="max-output-tokens",
        ),
        pytest.param(
            {"status": "incomplete", "incomplete_details": {"reason": "content_filter"}},
            True,
            id="content-filter",
        ),
        pytest.param(
            {"status": "failed", "error": {"code": "server_error", "message": _PROVIDER_LEAK}},
            True,
            id="failed",
        ),
        pytest.param({"status": "cancelled"}, True, id="cancelled"),
        pytest.param({"status": "queued"}, True, id="queued"),
        pytest.param({"status": "in_progress"}, True, id="in-progress"),
        pytest.param({}, True, id="missing"),
        pytest.param({"status": None}, True, id="null"),
        pytest.param({"status": "unexpected"}, True, id="unexpected"),
    ],
)
async def test_sdk_rejects_non_completed_response_status(
    fields: dict[str, object], populated: bool
) -> None:
    candidates = (_candidate(),) if populated else ()
    message = _sdk_message(_sdk_output_text(*candidates), status="completed")
    await _assert_sdk_response_unavailable(_sdk_response(message, **fields))


@pytest.mark.parametrize(
    ("fields", "completed_first"),
    [
        pytest.param({"status": "incomplete"}, False, id="incomplete"),
        pytest.param({"status": "in_progress"}, False, id="in-progress"),
        pytest.param({}, False, id="missing"),
        pytest.param({"status": None}, False, id="null"),
        pytest.param({"status": "incomplete"}, True, id="later-incomplete-message"),
    ],
)
async def test_sdk_rejects_non_completed_message_status(
    fields: dict[str, object], completed_first: bool
) -> None:
    text = _sdk_output_text(_candidate())
    messages = [_sdk_message(text, message_id="msg_non_completed", **fields)]
    if completed_first:
        messages.insert(0, _sdk_message(text, status="completed"))

    await _assert_sdk_response_unavailable(_sdk_response(*messages, status="completed"))


async def test_sdk_rejects_non_completed_message_status_with_unexpected_value() -> None:
    message = _sdk_message(_sdk_output_text(_candidate()), status="unexpected")

    # The SDK serializes its leniently constructed message before returning it.
    with pytest.warns(
        UserWarning,
        match=r"(?s)^Pydantic serializer warnings:.*field_name='status', input_value='unexpected'",
    ):
        await _assert_sdk_response_unavailable(_sdk_response(message, status="completed"))


@pytest.mark.parametrize(
    ("invalid_text", "valid_first", "response_status"),
    [
        pytest.param(
            '{"constraints":[{"description":"' + _PROVIDER_LEAK,
            False,
            "incomplete",
            id="truncated",
        ),
        pytest.param(
            json.dumps({"unexpected": _PROVIDER_LEAK}), False, "completed", id="invalid-shape"
        ),
        pytest.param(_PROVIDER_LEAK, True, "completed", id="malformed-later-text"),
    ],
)
async def test_sdk_translates_parse_validation_error(
    invalid_text: str, valid_first: bool, response_status: str
) -> None:
    parts: list[dict[str, object]] = [
        {"type": "output_text", "text": invalid_text, "annotations": []}
    ]
    if valid_first:
        parts.insert(0, _sdk_output_text(_candidate()))
    message = _sdk_message(*parts, status=response_status)

    error = await _assert_sdk_response_unavailable(_sdk_response(message, status=response_status))

    assert isinstance(error.__cause__, ValidationError)


async def test_sdk_completed_reasoning_and_message_return_constraints() -> None:
    reasoning: dict[str, object] = {
        "type": "reasoning",
        "id": "rs_synthetic",
        "status": "completed",
        "summary": [],
    }
    reasoning_without_status: dict[str, object] = {
        "type": "reasoning",
        "id": "rs_optional",
        "summary": [],
    }
    message = _sdk_message(_sdk_output_text(_candidate()), status="completed")
    requests: list[httpx2.Request] = []

    result = await _infer_with_sdk(
        _sdk_response(reasoning, reasoning_without_status, message, status="completed"), requests
    )

    assert [constraint.constraint_id for constraint in result] == ["synthetic-limit-1"]
    assert len(requests) == 1


async def test_sdk_mixed_refusal_and_valid_text_fails_closed() -> None:
    message = _sdk_message(
        _sdk_output_text(_candidate()),
        {"type": "refusal", "refusal": _PROVIDER_LEAK},
        status="completed",
    )

    await _assert_sdk_response_unavailable(_sdk_response(message, status="completed"))


async def test_object_double_without_response_status_fails_closed() -> None:
    client = _FakeOpenAIClient()
    client.responses.response = SimpleNamespace(output_parsed=_envelope((_candidate(),)))

    with pytest.raises(DependencyUnavailableError) as caught:
        await _adapter(client).infer(chunks=(_chunk(),))

    assert caught.value.message == _UNAVAILABLE_MESSAGE
