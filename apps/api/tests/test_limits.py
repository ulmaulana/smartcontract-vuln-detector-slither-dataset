from time import perf_counter

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from capstone_api.config import settings
from capstone_api.main import app
from capstone_api.model import Detector
from capstone_api.schemas import SourceInput

from test_inference import SOURCE

# Each opening is never closed, so the frozen normaliser rescans to the end of the source.
UNCLOSED = {"comment": "/* ", "double_quote": '"\\', "single_quote": "'\\"}


def submit(code):
    return SourceInput(filename="Unclosed.sol", source_code=code, input_method="paste")


@pytest.mark.parametrize("opening", UNCLOSED.values(), ids=UNCLOSED.keys())
def test_source_with_many_unclosed_openings_is_rejected_quickly(opening):
    code = opening * (settings().max_source_bytes // len(opening))
    start = perf_counter()
    with pytest.raises(HTTPException) as caught:
        submit(code)
    assert perf_counter() - start < 10
    assert caught.value.status_code == 422
    assert caught.value.detail["code"] == "unclosed_source"


@pytest.mark.parametrize("extra", [
    "// it's a comment with an apostrophe\n" * 500,
    "/* don't */\n" * 500,
    'string constant A = "/* // \\" text";\n' * 500,
    'string constant B = "first \\\n second";\n',
    "/* missing end",
], ids=["line_comment", "block_comment", "string", "escaped_newline", "single_unclosed"])
def test_ordinary_source_is_still_accepted(extra):
    assert submit(SOURCE + extra).source_code == SOURCE + extra


def test_detector_refuses_source_stored_before_the_check():
    detector = Detector()
    start = perf_counter()
    with pytest.raises(ValueError):
        detector.predict("/* " * 20_000)
    assert perf_counter() - start < 2


def test_body_limit_counts_bytes_without_content_length():
    def chunks():
        for _ in range(8):
            yield b" " * (1024 * 1024)

    with TestClient(app) as client:
        response = client.post(
            "/v1/auth/login", content=chunks(),
            headers={"Content-Type": "application/json", "X-Service-Token": settings().api_service_token},
        )
    assert "content-length" not in response.request.headers
    assert response.status_code == 413, response.json()
    assert response.json()["code"] == "body_too_large"
    assert response.headers["x-request-id"] == response.json()["request_id"]
