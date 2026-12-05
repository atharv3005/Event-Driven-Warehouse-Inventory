"""Async SQS dispatch batch consumer Lambda handler."""

from decimal import Decimal
import json
from typing import Any
from services.dispatch_service import dispatch_service
from utils.logger import logger
from utils.metrics import flush_metrics
from validation.schemas import DispatchJobMessageSchema, validate_payload


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    records = event.get("Records") or []
    logger.info("Processing SQS dispatch batch", extra={"recordCount": len(records)})

    batch_item_failures: list[dict[str, str]] = []

    for record in records:
        message_id = record.get("messageId", "")
        try:
            attrs = record.get("attributes") or {}
            logger.info(
                "Consuming dispatch message",
                extra={
                    "messageId": message_id,
                    "approximateReceiveCount": attrs.get("ApproximateReceiveCount"),
                },
            )

            body = json.loads(record["body"], parse_float=Decimal)
            validated_job = validate_payload(DispatchJobMessageSchema, body)
            dispatch_service.process_dispatch_job(validated_job)

            logger.info(
                "Successfully processed dispatch message",
                extra={"messageId": message_id, "dispatchId": validated_job.dispatchId},
            )
        except Exception as exc:
            logger.error(
                "Failed to process dispatch message. Marking for SQS retry.",
                extra={"messageId": message_id, "error": str(exc)},
            )
            batch_item_failures.append({"itemIdentifier": message_id})

    flush_metrics()

    logger.info(
        "Completed SQS dispatch batch processing",
        extra={
            "totalRecords": len(records),
            "failedRecords": len(batch_item_failures),
        },
    )

    return {"batchItemFailures": batch_item_failures}
