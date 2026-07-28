import pytest
from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def reset_state():
    main.rate_limiter.buckets.clear()
    main.rate_limiter.last_seen.clear()
    main.qr_cache.store.clear()
    yield


def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_valid_url_returns_200():
    response = client.post("/generate", json={"url": "https://example.com"})
    assert response.status_code == 200


def test_invalid_url_returns_400_or_422():
    response = client.post("/generate", json={"url": "not-a-valid-url"})
    assert response.status_code in (400, 422)


def test_response_content_type_is_png():
    response = client.post("/generate", json={"url": "https://example.com"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"


def test_rate_limiting_blocks_after_five_requests():
    for i in range(5):
        response = client.post("/generate", json={"url": f"https://example{i}.com"})
        assert response.status_code == 200

    response = client.post("/generate", json={"url": "https://example6.com"})
    assert response.status_code == 429
    body = response.json()
    assert body["error"] == "rate_limit_exceeded"
    assert "Retry-After" in response.headers


def test_cache_returns_same_png_for_identical_url():
    response_one = client.post("/generate", json={"url": "https://cached-example.com"})
    response_two = client.post("/generate", json={"url": "https://cached-example.com"})

    assert response_one.status_code == 200
    assert response_two.status_code == 200
    assert response_one.content == response_two.content


def test_different_urls_generate_different_pngs():
    response_one = client.post("/generate", json={"url": "https://siteone.com"})
    response_two = client.post("/generate", json={"url": "https://sitetwo.com"})

    assert response_one.status_code == 200
    assert response_two.status_code == 200
    assert response_one.content != response_two.content


def test_different_qr_settings_produce_different_cache_entries():
    response_default = client.post("/generate", json={"url": "https://settings-test.com"})
    response_custom = client.post(
        "/generate",
        json={"url": "https://settings-test.com", "box_size": 20, "border": 2},
    )

    assert response_default.status_code == 200
    assert response_custom.status_code == 200
    assert response_default.content != response_custom.content


def test_invalid_error_correction_returns_422():
    response = client.post("/generate", json={"url": "https://example.com", "error_correction": "Z"})
    assert response.status_code == 422
