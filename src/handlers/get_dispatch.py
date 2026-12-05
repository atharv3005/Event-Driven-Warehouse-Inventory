"""GET /dispatches/{dispatchId} and GET /godowns/{godownId}/dispatches Lambda handler."""

from typing import Any
from domain.errors import ValidationError
from services.dispatch_service import dispatch_service
from utils.logger import logger
from utils.response import handle_error, ok
from validation.schemas import QueryDispatchesSchema, validate_payload


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}
    dispatch_id = path_params.get("dispatchId")
    godown_id = path_params.get("godownId")

    try:
        if dispatch_id:
            dispatch = dispatch_service.get_dispatch(dispatch_id, godown_id=godown_id)
            return ok(dispatch.model_dump(exclude_none=True))

        if godown_id:
            validated_query = validate_payload(QueryDispatchesSchema, query_params)
            dispatches = dispatch_service.list_dispatches(
                godown_id, validated_query.status, validated_query.limit
            )
            return ok([d.model_dump(exclude_none=True) for d in dispatches])

        raise ValidationError("Either dispatchId or godownId must be specified")
    except Exception as exc:
        return handle_error(exc)
