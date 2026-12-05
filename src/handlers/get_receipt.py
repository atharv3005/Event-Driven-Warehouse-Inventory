"""GET /receipts/{receiptId} and GET /godowns/{godownId}/receipts/{receiptId} Lambda handler."""

from typing import Any
from domain.errors import ValidationError
from services.inventory_service import inventory_service
from utils.logger import logger
from utils.response import handle_error, ok


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    path_params = event.get("pathParameters") or {}
    receipt_id = path_params.get("receiptId")
    godown_id = path_params.get("godownId")

    try:
        if not receipt_id:
            raise ValidationError("Path parameter receiptId is required")

        receipt = inventory_service.get_receipt(receipt_id, godown_id=godown_id)
        return ok(receipt.model_dump(exclude_none=True))
    except Exception as exc:
        return handle_error(exc)
