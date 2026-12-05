"""API Gateway proxy response and domain error handling helpers."""

import json
from typing import Any, Optional
from domain.errors import DomainError, ValidationError
from utils.logger import logger


def parse_json_body(event: dict[str, Any]) -> Any:
    raw = event.get("body")
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValidationError("Invalid JSON in request body") from exc

CORS_HEADERS: dict[str, str] = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Requested-With, Idempotency-Key, idempotency-key",
}


def build_response(
    status_code: int,
    body: Any,
    additional_headers: Optional[dict[str, str]] = None,
) -> dict[str, Any]:
    headers = {**CORS_HEADERS, **(additional_headers or {})}
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": body if isinstance(body, str) else json.dumps(body),
    }


def ok(data: Any, headers: Optional[dict[str, str]] = None) -> dict[str, Any]:
    return build_response(200, {"success": True, "data": data}, headers)


def created(data: Any, headers: Optional[dict[str, str]] = None) -> dict[str, Any]:
    return build_response(201, {"success": True, "data": data}, headers)


def accepted(data: Any, headers: Optional[dict[str, str]] = None) -> dict[str, Any]:
    return build_response(202, {"success": True, "data": data}, headers)


def no_content(headers: Optional[dict[str, str]] = None) -> dict[str, Any]:
    return build_response(204, "", headers)


def handle_error(error: Exception) -> dict[str, Any]:
    if isinstance(error, DomainError):
        logger.warning(
            "Domain error occurred",
            extra={
                "errorCode": error.error_code,
                "statusCode": error.status_code,
                "errorMessage": error.message,
            },
        )
        return build_response(
            error.status_code,
            {
                "success": False,
                "error": {
                    "code": error.error_code,
                    "message": error.message,
                },
            },
        )

    logger.exception("Unhandled internal error")
    return build_response(
        500,
        {
            "success": False,
            "error": {
                "code": "INTERNAL_SERVER_ERROR",
                "message": "An unexpected internal error occurred. Please try again later.",
            },
        },
    )
