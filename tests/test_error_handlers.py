from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from src.shared.error_handlers import register_error_handlers
from src.shared.errors import NotFoundError


def create_test_app() -> FastAPI:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/app-error")
    def app_error():
        raise NotFoundError(
            "Payment not found",
            code="PAYMENT_NOT_FOUND",
            details={"payment_id": "payment-1"},
        )

    @app.get("/http-error")
    def http_error():
        raise HTTPException(status_code=403, detail="Access denied")

    @app.get("/http-error-headers")
    def http_error_headers():
        raise HTTPException(
            status_code=401,
            detail="Token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.get("/http-error-detail")
    def http_error_detail():
        raise HTTPException(
            status_code=409,
            detail={
                "code": "DUPLICATE_RECORD",
                "message": "Record already exists",
                "details": {"record_id": "record-1"},
            },
        )

    @app.get("/validation")
    def validation(count: int):
        return {"count": count}

    @app.get("/unexpected")
    def unexpected():
        raise RuntimeError("secret internals")

    return app


app = create_test_app()
client = TestClient(app, raise_server_exceptions=False)


def test_app_error_response():
    response = client.get("/app-error")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "PAYMENT_NOT_FOUND",
            "message": "Payment not found",
            "details": {"payment_id": "payment-1"},
        }
    }


def test_http_exception_string_detail():
    response = client.get("/http-error")

    assert response.status_code == 403
    assert response.json() == {
        "error": {"code": "FORBIDDEN", "message": "Access denied"}
    }


def test_http_exception_preserves_headers():
    response = client.get("/http-error-headers")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {
        "error": {"code": "UNAUTHORIZED", "message": "Token required"}
    }


def test_http_exception_dict_detail():
    response = client.get("/http-error-detail")

    assert response.status_code == 409
    assert response.json() == {
        "error": {
            "code": "DUPLICATE_RECORD",
            "message": "Record already exists",
            "details": {"record_id": "record-1"},
        }
    }


def test_request_validation_error():
    response = client.get("/validation", params={"count": "not-a-number"})

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["message"] == "Request validation failed"
    assert isinstance(body["error"]["details"], list)
    assert body["error"]["details"][0]["loc"] == ["query", "count"]


def test_route_not_found_uses_envelope():
    response = client.get("/missing")

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "NOT_FOUND", "message": "Not Found"}
    }


def test_unexpected_error_is_sanitized(caplog):
    response = client.get("/unexpected")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "INTERNAL_ERROR",
            "message": "An unexpected error occurred",
        }
    }
    assert "secret internals" not in response.text
    assert "Traceback" not in response.text
    assert "Unhandled exception while processing GET /unexpected" in caplog.text
