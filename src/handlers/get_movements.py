"""GET /godowns/{godownId}/movements Lambda handler."""

from typing import Any
from domain.errors import ValidationError
from services.inventory_service import inventory_service
from utils.logger import logger
from utils.response import handle_error, ok
from validation.schemas import QueryMovementsSchema, validate_payload


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    path_params = event.get("pathParameters") or {}
    godown_id = path_params.get("godownId")

    try:
        if not godown_id:
            raise ValidationError("Path parameter godownId is required")

        query_params = event.get("queryStringParameters") or {}
        validated_query = validate_payload(QueryMovementsSchema, query_params)
        movements = inventory_service.get_movements(godown_id, validated_query)
        return ok([m.model_dump(exclude_none=True) for m in movements])
    except Exception as exc:
        return handle_error(exc)
