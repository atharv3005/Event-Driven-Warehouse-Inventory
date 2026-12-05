"""POST /godowns Lambda handler."""

from typing import Any
from services.inventory_service import inventory_service
from utils.logger import logger
from utils.metrics import metrics
from utils.response import created, handle_error, parse_json_body
from validation.schemas import CreateGodownSchema, validate_payload


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    logger.info(
        "Received create godown request",
        extra={"path": event.get("path"), "httpMethod": event.get("httpMethod")},
    )
    try:
        raw_body = parse_json_body(event)
        input_data = validate_payload(CreateGodownSchema, raw_body)
        godown = inventory_service.create_godown(input_data)
        metrics.flush_metrics()
        return created(godown.model_dump(exclude_none=True))
    except Exception as exc:
        return handle_error(exc)
