"""GET /godowns/{godownId}/capacity Lambda handler."""

from typing import Any
from domain.errors import ValidationError
from services.inventory_service import inventory_service
from utils.logger import logger
from utils.response import handle_error, ok


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    path_params = event.get("pathParameters") or {}
    godown_id = path_params.get("godownId")

    try:
        if not godown_id:
            raise ValidationError("Path parameter godownId is required")

        overview = inventory_service.get_capacity_overview(godown_id)
        return ok(overview.model_dump(exclude_none=True))
    except Exception as exc:
        return handle_error(exc)
