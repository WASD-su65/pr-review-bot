import pytest
from fastapi.testclient import TestClient

import app as app_module
from reviewer import ReviewError

import httpx2

from prometheus_client import REGISTRY

TEST_KEY = "test-key"
AUTH = {"X-API-Key": TEST_KEY}

@pytest.fixture(autouse=True)
def set_api_key(monkeypatch):
    monkeypatch.setenv("REVIEW_API_KEY", TEST_KEY)

client = TestClient(app_module.app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_review_returns_model_result(monkeypatch):
    fake = {"summary": "ok", "notes": ["a", "b"]}
    monkeypatch.setattr(app_module, "summarize_diff", lambda diff: fake)
    response = client.post("/review", json={"diff": "some diff"}, headers=AUTH)
    assert response.status_code == 200
    assert response.json() == fake


def test_review_rejects_empty_diff():
    response = client.post("/review", json={"diff": "   "}, headers=AUTH)
    assert response.status_code == 400


def test_review_rejects_huge_diff():
    response = client.post("/review", json={"diff": "x" * 100_001}, headers=AUTH)
    assert response.status_code == 413


def test_review_returns_502_when_model_output_invalid(monkeypatch):
    def boom(diff):
        raise ReviewError("bad output")

    monkeypatch.setattr(app_module, "summarize_diff", boom)
    response = client.post("/review", json={"diff": "some diff"}, headers=AUTH)
    assert response.status_code == 502
    
def test_review_rejects_missing_key():
    response = client.post("/review", json={"diff": "some diff"})
    assert response.status_code == 401


def test_review_rejects_wrong_key():
    response = client.post("/review", json={"diff": "some diff"}, headers={"X-API-Key": "wrong"})
    assert response.status_code == 401


def test_review_fails_closed_when_server_key_missing(monkeypatch):
    monkeypatch.delenv("REVIEW_API_KEY")
    response = client.post("/review", json={"diff": "some diff"}, headers=AUTH)
    assert response.status_code == 500


def test_health_does_not_need_key():
    response = client.get("/health")
    assert response.status_code == 200

def test_review_returns_504_on_model_timeout(monkeypatch):
    def slow(diff):
        raise httpx2.ReadTimeout("timed out")

    monkeypatch.setattr(app_module, "summarize_diff", slow)
    response = client.post("/review", json={"diff": "some diff"}, headers=AUTH)
    assert response.status_code == 504
    
def count(outcome):
    return REGISTRY.get_sample_value("reviews_total", {"outcome": outcome}) or 0


def test_metrics_endpoint_is_open():
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "model_request_seconds" in response.text


def test_successful_review_is_counted(monkeypatch):
    monkeypatch.setattr(app_module, "summarize_diff", lambda diff: {"summary": "s", "notes": ["n"]})
    before = count("ok")
    client.post("/review", json={"diff": "some diff"}, headers=AUTH)
    assert count("ok") == before + 1


def test_timeout_is_counted(monkeypatch):
    def slow(diff):
        raise httpx2.ReadTimeout("timed out")

    monkeypatch.setattr(app_module, "summarize_diff", slow)
    before = count("timeout")
    client.post("/review", json={"diff": "some diff"}, headers=AUTH)
    assert count("timeout") == before + 1