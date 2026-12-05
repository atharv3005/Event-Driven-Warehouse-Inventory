"""POST /godowns/{godownId}/dispatches Lambda handler."""

from typing import Any
from domain.errors import ValidationError
from services.dispatch_service import dispatch_service
from utils.logger import logger
from utils.metrics import metrics
from utils.response import accepted, handle_error, parse_json_body
from validation.schemas import CreateDispatchSchema, validate_payload


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    path_params = event.get("pathParameters") or {}
    godown_id = path_params.get("godownId")

    try:
        if not godown_id:
            raise ValidationError("Path parameter godownId is required")

        headers = event.get("headers") or {}
        idempotency_key = (
            headers.get("Idempotency-Key")
            or headers.get("idempotency-key")
            or headers.get("IDEMPOTENCY-KEY")
        )

        raw_body = parse_json_body(event)
        input_data = validate_payload(CreateDispatchSchema, raw_body)

        dispatch, idempotent_replay = dispatch_service.create_dispatch(
            godown_id, input_data, idempotency_key
        )

        resp_headers: dict[str, str] = {}
        if idempotent_replay:
            resp_headers["X-Idempotent-Replay"] = "true"

        metrics.flush_metrics()
        return accepted(dispatch.model_dump(exclude_none=True), resp_headers)
    except Exception as exc:
        return handle_error(exc)
