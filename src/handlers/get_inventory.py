"""GET /godowns/{godownId}/inventory and SKU lookup Lambda handler."""

from typing import Any
from domain.errors import ValidationError
from services.inventory_service import inventory_service
from utils.logger import logger
from utils.response import handle_error, ok
from validation.schemas import QueryInventorySchema, validate_payload


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}
    godown_id = path_params.get("godownId")

    try:
        if not godown_id:
            raise ValidationError("Path parameter godownId is required")

        validated_query = validate_payload(QueryInventorySchema, query_params)

        path_commodity = path_params.get("commodity")
        path_variety = path_params.get("variety")

        commodity = path_commodity or validated_query.commodity
        variety = path_variety or validated_query.variety
        query_sku = validated_query.sku

        if (commodity and not variety) or (variety and not commodity):
            raise ValidationError("Both commodity and variety must be specified together")

        if commodity and variety:
            item = inventory_service.get_inventory_by_sku(godown_id, commodity, variety)
            return ok(item.model_dump(exclude_none=True))

        if query_sku is not None:
            parts = query_sku.split("-", 1)
            if len(parts) != 2 or not parts[0] or not parts[1]:
                raise ValidationError("Query parameter 'sku' must be in '<COMMODITY>-<VARIETY>' format")
            item = inventory_service.get_inventory_by_sku(godown_id, parts[0], parts[1])
            return ok(item.model_dump(exclude_none=True))

        items = inventory_service.get_inventory(godown_id)
        return ok([i.model_dump(exclude_none=True) for i in items])
    except Exception as exc:
        return handle_error(exc)
