"""GET /godowns and GET /godowns/{godownId} Lambda handler."""

from typing import Any
from repositories.godown_repository import godown_repository
from services.inventory_service import inventory_service
from utils.logger import logger
from utils.response import handle_error, ok


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    path_params = event.get("pathParameters") or {}
    godown_id = path_params.get("godownId")

    try:
        if godown_id:
            godown = inventory_service.get_godown(godown_id)
            return ok(godown.model_dump(exclude_none=True))

        godowns = godown_repository.list_godowns()
        return ok([g.model_dump(exclude_none=True) for g in godowns])
    except Exception as exc:
        return handle_error(exc)
