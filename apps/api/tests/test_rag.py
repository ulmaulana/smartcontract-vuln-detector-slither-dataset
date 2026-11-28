from hashlib import sha256
import json
from types import SimpleNamespace

import httpx
import pytest

from capstone_api.config import Settings
from capstone_api.rag import Chunk, RagError, RagService, Retrieved, validate_output

CHUNK = Chunk("ref-01", "Solidity", "https://docs.soliditylang.org/en/latest/security-considerations.html",
              "Periksa perubahan state sebelum panggilan eksternal.", ("reentrancy",), sha256(b"fixture").hexdigest())
RETRIEVAL = {"reentrancy": [Retrieved(CHUNK, 0.12)]}
PREDICTIONS = [{"label": "reentrancy", "threshold": 0.575, "score": 0.8}]


def data(citation="ref-01"):
    return json.dumps({"items": [{"label": "reentrancy", "explanation": "Tinjau urutan state.",
                                  "citation_ids": [citation], "mitigations": [
                                      {"text": "Terapkan checks-effects-interactions.", "citation_ids": [citation]}
                                  ]}]})


def test_references_must_have_been_retrieved():
    items, citations = validate_output(data(), RETRIEVAL)
    assert items[0]["label"] == "reentrancy"
    assert citations[0]["url"] == CHUNK.url
    with pytest.raises(RagError, match="unretrieved_citation"):
        validate_output(data("unrelated"), RETRIEVAL)
    with pytest.raises(RagError, match="invalid_deepseek_json"):
        validate_output("{", RETRIEVAL)


def service(handler, *, key="fixture-key", retries=0):
    cfg = Settings(app_env="test", deepseek_api_key=key, llm_max_retries=retries)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    instance = RagService(cfg, client)
    instance.retriever = SimpleNamespace(
        retrieve=lambda labels, source: RETRIEVAL,
        collection_name="fixture", corpus_version="fixture", revision="a" * 40,
    )
    return instance


def test_deepseek_request_and_validated_response():
    def fake(request):
        assert request.url.path == "/chat/completions"
        assert request.headers["Authorization"] == "Bearer fixture-key"
        payload = json.loads(request.content)
        assert payload["model"] == "deepseek-flash"
        assert payload["response_format"] == {"type": "json_object"}
        content = json.loads(payload["messages"][1]["content"])
        assert content["source_excerpt"] == "contract Review {}"
        assert content["detected_categories"] == PREDICTIONS
        assert content["references"]["reentrancy"][0]["chunk_id"] == CHUNK.chunk_id
        return httpx.Response(200, json={"model": "fixture-model", "choices": [
            {"message": {"content": data()}, "finish_reason": "stop"}
        ]})
    result = service(fake).explain("contract Review {}", PREDICTIONS)
    assert result.status == "completed"
    assert result.provenance["response_model"] == "fixture-model"
    assert len(result.citations) == 1


def test_progress_reports_real_stages_in_order():
    stages = []
    ok = httpx.Response(200, json={"choices": [{"message": {"content": data()}, "finish_reason": "stop"}]})
    assert service(lambda _: ok).explain("contract Review {}", PREDICTIONS, stages.append).status == "completed"
    assert stages == ["retrieving", "generating", "validating"]

    calls, retried = iter([httpx.Response(503), ok]), []
    rag = service(lambda _: next(calls), retries=1)
    assert rag.explain("contract Review {}", PREDICTIONS, retried.append).status == "completed"
    assert retried == ["retrieving", "generating", "generating_retry", "validating"]


@pytest.mark.parametrize(("status", "expected"), [
    (429, "deepseek_rate_limit"), (401, "deepseek_auth_failed"), (503, "deepseek_unavailable"),
])
def test_provider_errors(status, expected):
    result = service(lambda _: httpx.Response(status)).explain("contract Review {}", PREDICTIONS)
    assert result.status == "failed" and result.error_code == expected and not result.items


def test_provider_timeout_empty_key_and_insufficient_context():
    def timeout(request):
        raise httpx.ReadTimeout("budget", request=request)
    result = service(timeout).explain("contract Review {}", PREDICTIONS)
    assert result.status == "failed" and result.error_code == "deepseek_timeout"
    blank = service(lambda _: pytest.fail("request made without key"), key="")
    assert blank.explain("contract Review {}", PREDICTIONS).status == "not_configured"
    empty = service(lambda _: pytest.fail("request made without context"))
    empty.retriever.retrieve = lambda *_: {}
    assert empty.explain("contract Review {}", PREDICTIONS).status == "insufficient_context"
