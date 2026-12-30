from datetime import timedelta
import os
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, func, select

from capstone_api.auth import digest, rate_limit
from capstone_api.config import settings
from capstone_api.db import session
from capstone_api.main import app
from capstone_api.model import Detector
from capstone_api.models import AuthSession, Job, LoginLimit, Prediction, now
from capstone_api.worker import Worker

from test_inference import SOURCE

pytestmark = pytest.mark.skipif(
    os.getenv("CAPSTONE_TEST_POSTGRES") != "1",
    reason="Perlu PostgreSQL uji yang telah dimigrasi",
)
SERVICE = {"X-Service-Token": settings().api_service_token}


@pytest.fixture(scope="module", autouse=True)
def fresh_limits():
    # Every run shares the "testclient" address, so earlier runs would use up its quota.
    with session() as db:
        db.execute(delete(LoginLimit))
        db.commit()


@pytest.fixture(scope="module")
def worker():
    instance = Worker(Detector())
    yield instance
    instance.rag.client.close()


def account(client):
    data = {"name": "Pengguna uji", "email": f"{uuid4().hex}@example.test", "password": "password-for-local-test"}
    assert client.post("/v1/auth/register", json=data, headers=SERVICE).status_code == 201
    result = client.post("/v1/auth/login", json={k: data[k] for k in ("email", "password")}, headers=SERVICE)
    assert result.status_code == 200
    return data, {**SERVICE, "Authorization": "Bearer " + result.json()["token"]}


def body(name="BalanceView.sol", code=SOURCE):
    return {"filename": name, "source_code": code, "input_method": "paste"}


def drain(worker):
    for _ in range(10):
        if not worker.step():
            return
    pytest.fail("Antrean uji tidak habis")


def test_persist_auth_filter_and_rerun(worker):
    with TestClient(app) as client:
        credentials, header = account(client)
        _, other = account(client)
        idempotent = {**header, "Idempotency-Key": str(uuid4())}
        response = client.post("/v1/analyses", json=body(), headers=idempotent)
        assert response.status_code == 202, response.json()
        analysis_id = response.json()["id"]
        again = client.post("/v1/analyses", json=body(), headers=idempotent)
        assert again.json()["id"] == analysis_id
        assert client.post("/v1/analyses", json=body("Changed.sol"), headers=idempotent).status_code == 409
        path = "/v1/analyses/" + analysis_id
        assert client.get(path, headers=other).status_code == 404
        assert client.get(path, headers=header).json()["predictions"] == []
        drain(worker)
        result = client.get(path, headers=header).json()
        assert result["classification_status"] == "completed"
        assert len(result["predictions"]) == 8 and result["source_code"] == SOURCE
        history = client.get("/v1/analyses?q=Balance&status=completed&limit=1", headers=header).json()
        assert history["total"] == 1 and history["items"][0]["id"] == analysis_id
        new = client.post(path + "/rerun", headers=header)
        assert new.status_code == 202 and new.json()["parent_id"] == analysis_id
        assert client.post("/v1/auth/logout", headers=header).status_code == 204
        assert client.get(path, headers=header).status_code == 401
        login = client.post("/v1/auth/login", json={k: credentials[k] for k in ("email", "password")}, headers=SERVICE)
        new_header = {**SERVICE, "Authorization": "Bearer " + login.json()["token"]}
        assert client.get(path, headers=new_header).json()["predictions"] == result["predictions"]
        drain(worker)


def test_inputs(worker):
    with TestClient(app) as client:
        _, header = account(client)
        for payload, status in [
            (body("a.txt"), 422), (body(code=" "), 422), (body(code="x\0y"), 422),
            (body(code="x" * (settings().max_source_bytes + 1)), 413),
        ]:
            result = client.post("/v1/analyses", json=payload, headers=header)
            assert result.status_code == status, result.json()
            assert "request_id" in result.json()


def test_remember_session_renews_but_plain_session_does_not():
    with TestClient(app) as client:
        data, _ = account(client)
        credentials = {k: data[k] for k in ("email", "password")}
        plain = client.post("/v1/auth/login", json=credentials, headers=SERVICE).json()
        kept = client.post("/v1/auth/login", json={**credentials, "remember": True}, headers=SERVICE).json()
        assert plain["remember"] is False and kept["remember"] is True
        config = settings()
        for login, ttl in ((plain, config.session_ttl_seconds), (kept, config.remember_session_ttl_seconds)):
            with session() as db:
                stored = db.get(AuthSession, digest(login["token"]))
                assert abs((stored.expires_at - now()).total_seconds() - ttl) < 60
                stored.expires_at = now() + timedelta(days=1)
                db.commit()
        bearer = lambda login: {**SERVICE, "Authorization": "Bearer " + login["token"]}
        renewed = client.get("/v1/auth/me", headers=bearer(kept))
        assert renewed.status_code == 200 and "x-session-expires" in renewed.headers
        assert "x-session-expires" not in client.get("/v1/auth/me", headers=bearer(kept)).headers
        assert "x-session-expires" not in client.get("/v1/auth/me", headers=bearer(plain)).headers
        with session() as db:
            assert db.get(AuthSession, digest(kept["token"])).expires_at > now() + timedelta(days=2)
            assert db.get(AuthSession, digest(plain["token"])).expires_at < now() + timedelta(days=2)
        assert client.post("/v1/auth/logout", headers=bearer(kept)).status_code == 204
        assert client.get("/v1/auth/me", headers=bearer(kept)).status_code == 401


@pytest.fixture
def proxied(monkeypatch):
    """Requests arriving through the BFF, which reports the visitor's address."""
    token = "service-token-for-local-tests-only"
    monkeypatch.setattr(settings(), "api_service_token", token)

    def headers(address=None):
        return {"X-Service-Token": token, **({"X-Client-IP": address} if address else {})}
    return headers


def visitor():
    return "test-" + uuid4().hex


def registered(client, headers):
    data = {"name": "Pengguna uji", "email": f"{uuid4().hex}@example.test", "password": "password-for-local-test"}
    assert client.post("/v1/auth/register", json=data, headers=headers).status_code == 201
    return {k: data[k] for k in ("email", "password")}


def test_failed_logins_elsewhere_do_not_lock_the_owner_out(proxied):
    with TestClient(app) as client:
        owner, attacker = proxied(visitor()), proxied(visitor())
        credentials = registered(client, owner)
        wrong = {**credentials, "password": "wrong-password-guess"}
        codes = [client.post("/v1/auth/login", json=wrong, headers=attacker).status_code for _ in range(13)]
        assert codes == [401] * 12 + [429]
        assert client.post("/v1/auth/login", json=credentials, headers=owner).status_code == 200


def test_successful_login_clears_failed_attempts(proxied):
    with TestClient(app) as client:
        header = proxied(visitor())
        credentials = registered(client, header)
        for _ in range(14):
            assert client.post("/v1/auth/login", json=credentials, headers=header).status_code == 200


def test_guessing_one_account_from_many_addresses_is_limited(proxied):
    with TestClient(app) as client:
        credentials = registered(client, proxied(visitor()))
        with session() as db:
            for _ in range(100):
                rate_limit(db, f"login-email:{credentials['email']}", 100, 600)
        response = client.post("/v1/auth/login", json={**credentials, "password": "wrong-password-guess"},
                               headers=proxied(visitor()))
        assert response.status_code == 429


def test_current_password_guesses_are_limited(proxied):
    with TestClient(app) as client:
        header = proxied(visitor())
        credentials = registered(client, header)
        login = client.post("/v1/auth/login", json=credentials, headers=header).json()
        bearer = {**header, "Authorization": "Bearer " + login["token"]}
        change = {"current_password": "wrong-password-guess", "new_password": "another-local-password"}
        codes = [client.post("/v1/auth/change-password", json=change, headers=bearer).status_code for _ in range(6)]
        assert codes == [422] * 5 + [429]


def test_changing_the_password_clears_failed_guesses(proxied):
    with TestClient(app) as client:
        header = proxied(visitor())
        credentials = registered(client, header)
        login = client.post("/v1/auth/login", json=credentials, headers=header).json()
        bearer = {**header, "Authorization": "Bearer " + login["token"]}
        same = {"current_password": credentials["password"], "new_password": credentials["password"]}
        for _ in range(7):
            assert client.post("/v1/auth/change-password", json=same, headers=bearer).status_code == 204


def test_production_does_not_count_the_proxy_as_one_visitor(proxied, monkeypatch):
    monkeypatch.setattr(settings(), "app_env", "production")
    with TestClient(app) as client:
        for _ in range(21):
            registered(client, proxied())


def test_recovered_lease_rejects_stale_commit(worker):
    with TestClient(app) as client:
        _, header = account(client)
        response = client.post("/v1/analyses", json=body("Lease.sol"), headers=header)
        assert response.status_code == 202
        stale = worker.claim()
        assert str(stale.analysis_id) == response.json()["id"]
        with session() as db:
            db.get(Job, stale.id).lease_expires_at = now() - timedelta(seconds=1)
            db.commit()
        new_worker = Worker(worker.detector, worker.rag)
        current = new_worker.claim()
        assert current.id == stale.id and current.token != stale.token
        predictions = worker.detector.predict(stale.source)
        worker.persist_classification(stale, predictions)
        new_worker.persist_classification(current, predictions)
        with session() as db:
            count = db.scalar(select(func.count()).select_from(Prediction)
                              .where(Prediction.analysis_id == stale.analysis_id))
            assert count == 8
        drain(new_worker)


def test_blank_rag_preserves_outputs_and_can_be_retried(worker):
    # Controlled positive status tests orchestration without supplying a vulnerable contract.
    with TestClient(app) as client:
        _, header = account(client)
        response = client.post("/v1/analyses", json=body("Rag.sol"), headers=header)
        path = "/v1/analyses/" + response.json()["id"]
        work = worker.claim()
        assert str(work.analysis_id) == response.json()["id"]
        safe_predictions = worker.detector.predict(SOURCE)
        safe_predictions[0] = {**safe_predictions[0], "score": 0.99, "detected": True}
        worker.persist_classification(work, safe_predictions)
        worker.rag.cfg.deepseek_api_key = ""
        drain(worker)
        waiting = client.get(path, headers=header).json()
        assert waiting["rag_status"] == "not_requested" and waiting["explanations"] == []
        requested = client.post(path + "/explanations", headers=header)
        assert requested.status_code == 202 and requested.json()["rag_status"] == "pending"
        queued = client.get(path, headers=header).json()["explanations"][0]
        assert queued["stage"] == "queued"
        drain(worker)
        before = client.get(path, headers=header).json()
        assert before["rag_status"] == "not_configured" and len(before["predictions"]) == 8
        assert before["explanations"][0]["stage"] == "done"
        retry = client.post(path + "/explanations/retry", headers=header)
        assert retry.status_code == 202
        assert client.post(path + "/explanations/retry", headers=header).status_code == 409
        drain(worker)
        after = client.get(path, headers=header).json()
        assert after["predictions"] == before["predictions"]
        assert [item["revision"] for item in after["explanations"]] == [2, 1]


def test_researcher_report_permissions_and_frozen_uat():
    from capstone_api.benchmark import audit
    from capstone_api.cli import predictions
    from capstone_api.evaluation import UAT_SCENARIOS
    from capstone_api.models import EvaluationRun, UatPlan, User
    from test_benchmark import fixture

    with TestClient(app) as client:
        credentials, owner = account(client)
        _, reader = account(client)
        assert client.get("/v1/evaluations/reviews", headers=owner).status_code == 403
        with session() as db:
            user = db.scalar(select(User).where(User.email == credentials["email"]))
            user.role = "researcher"
            researcher_id = user.id
            db.add(UatPlan(recorder_id=researcher_id, version="test-1.0.0",
                           participants={"P1": "uji", "P2": "uji"}, scenarios=UAT_SCENARIOS))
            db.commit()
        uat_data = {"participant": "P1", "version": "test-1.0.0", "scenario": "auth", "accepted": True}
        assert client.post("/v1/evaluations/uat-reviews", headers=owner, json=uat_data).status_code == 201
        assert client.post("/v1/evaluations/uat-reviews", headers=owner, json={**uat_data, "participant": "P3"}).status_code == 422
        review = client.get("/v1/evaluations/reviews", headers=owner).json()["uat"][0]
        assert review["expected"] == 2 * len(UAT_SCENARIOS)
        assert review["recorded"] == 1 and review["acceptance"] is None

        cohort = fixture()
        checked = audit(cohort)
        capstone = predictions(cohort, checked)
        baseline = {
            "system": "eh", "artifact_sha256": cohort.eh_sha256,
            "manifest_sha256": checked["manifest_sha256"],
            "runner_version": "fixture test double", "preprocessing": "fixture test double",
            "results": [{**row, "duration_ms": 1, "status": "ok",
                         "predictions": {"EH_arithmetic": {"detected": False}}}
                        for row in checked["included"]],
        }
        package = {"schema_version": 1, "cohort": cohort.model_dump(mode="json"),
                   "capstone": capstone.model_dump(mode="json"), "eh": baseline}
        imported = client.post("/v1/evaluations/import", headers=owner, json=package)
        assert imported.status_code == 201, imported.json()
        summary = imported.json()
        assert summary["contract_count"] == 4
        path = "/v1/evaluations/" + summary["id"]
        assert client.get(path, headers=reader).status_code == 404
        with session() as db:
            db.get(EvaluationRun, UUID(summary["id"])).published = True
            db.commit()
        report = client.get(path, headers=reader)
        assert report.status_code == 200, report.json()
        assert report.json()["metrics"]["eh"]["assigned"] == 4
        assert report.json()["audit"]["excluded_count"] == 1
