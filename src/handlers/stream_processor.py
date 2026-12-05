"""DynamoDB Streams outbox publisher & projection/capacity audit Lambda handler."""

from decimal import Decimal
import time
from typing import Any
from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError
from domain.models import DispatchJobMessage
from repositories.godown_repository import godown_repository
from utils.dynamo_client import from_dynamodb_value, get_table
from utils.logger import logger
from utils.metrics import MetricUnit, flush_metrics, metrics
from utils.response import serialize_json
from utils.sqs_client import get_dispatch_queue_url, get_sqs_client

_deserializer = TypeDeserializer()
_processed_event_ids: set[str] = set()


def _unmarshall_image(raw_image: dict[str, Any]) -> dict[str, Any]:
    raw = {k: _deserializer.deserialize(v) for k, v in raw_image.items()}
    return from_dynamodb_value(raw)


def _claim_movement_event(event_id: str) -> bool:
    """Persistently claim a stream movement event ID so retries never double-count metrics."""
    if event_id in _processed_event_ids:
        return False

    try:
        get_table().put_item(
            Item={
                "PK": f"STREAM_EVENT#{event_id}",
                "SK": "PROCESSED",
                "eventId": event_id,
                "ttl": int(time.time()) + 86400,
            },
            ConditionExpression="attribute_not_exists(PK)",
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            _processed_event_ids.add(event_id)
            return False
        raise

    _processed_event_ids.add(event_id)
    if len(_processed_event_ids) > 5000:
        _processed_event_ids.clear()
    return True


def _publish_dispatch_outbox(item: dict[str, Any]) -> None:
    if item.get("status") != "PENDING":
        return

    queue_url = get_dispatch_queue_url()
    if not queue_url:
        raise RuntimeError("DISPATCH_QUEUE_URL is not configured for stream outbox publishing")

    job_message = DispatchJobMessage(
        dispatchId=str(item["dispatchId"]),
        godownId=str(item["godownId"]),
        commodity=str(item["commodity"]),
        variety=str(item["variety"]),
        quantityKg=item["quantityKg"],
        buyerId=str(item["buyerId"]),
        vehicleNumber=str(item["vehicleNumber"]),
        timestamp=str(item["createdAt"]),
    )

    get_sqs_client().send_message(
        QueueUrl=queue_url,
        MessageBody=serialize_json(job_message.model_dump(exclude_none=True)),
        MessageAttributes={
            "DispatchId": {"DataType": "String", "StringValue": job_message.dispatchId},
            "GodownId": {"DataType": "String", "StringValue": job_message.godownId},
        },
    )
    logger.info(
        "Published dispatch job to SQS from DynamoDB stream outbox",
        extra={"dispatchId": job_message.dispatchId, "godownId": job_message.godownId},
    )


def _process_movement_projection(unmarshalled: dict[str, Any], event_id: str | None) -> None:
    if event_id and not _claim_movement_event(event_id):
        logger.info("Skipping duplicate movement stream event", extra={"eventId": event_id})
        return

    movement_id = unmarshalled.get("movementId")
    godown_id = str(unmarshalled.get("godownId", ""))
    movement_type = unmarshalled.get("type")
    commodity = unmarshalled.get("commodity")
    variety = unmarshalled.get("variety")
    quantity_kg = unmarshalled.get("quantityKg", Decimal(0))

    logger.info(
        "Processing stock movement stream projection",
        extra={
            "movementId": movement_id,
            "godownId": godown_id,
            "type": movement_type,
            "commodity": commodity,
            "variety": variety,
            "quantityKg": quantity_kg,
        },
    )

    metrics.add_metric(name="StockMovementEvents", unit=MetricUnit.Count, value=1)

    if movement_type in ("RECEIPT", "GOODS_RECEIPT"):
        metrics.add_metric(name="StreamInwardReceivedKg", unit=MetricUnit.Count, value=quantity_kg)
    elif movement_type == "DISPATCH":
        metrics.add_metric(name="StreamOutwardDispatchedKg", unit=MetricUnit.Count, value=quantity_kg)

    try:
        godown = godown_repository.get_godown_by_id(godown_id)
        if godown:
            total_calculated = godown.currentStockKg + godown.availableCapacityKg
            if total_calculated != godown.capacityKg:
                logger.error(
                    "CRITICAL: Godown capacity aggregate inconsistency detected!",
                    extra={
                        "godownId": godown.godownId,
                        "capacityKg": godown.capacityKg,
                        "currentStockKg": godown.currentStockKg,
                        "availableCapacityKg": godown.availableCapacityKg,
                        "deltaKg": total_calculated - godown.capacityKg,
                    },
                )
                metrics.add_metric(name="CapacityInconsistencyDetected", unit=MetricUnit.Count, value=1)
            else:
                utilization_pct = (
                    (godown.currentStockKg / godown.capacityKg) * 100
                    if godown.capacityKg > 0
                    else 0
                )
                metrics.add_metric(
                    name="GodownUtilizationPct", unit=MetricUnit.Percent, value=utilization_pct
                )
    except Exception as audit_err:
        logger.warning(
            "Failed to audit godown aggregate consistency during stream processing",
            extra={"godownId": godown_id, "error": str(audit_err)},
        )


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    records = event.get("Records") or []
    logger.info("Processing DynamoDB stream batch", extra={"recordCount": len(records)})

    batch_item_failures: list[dict[str, str]] = []

    for record in records:
        event_id = record.get("eventID")
        dynamodb_data = record.get("dynamodb") or {}
        item_identifier = dynamodb_data.get("SequenceNumber") or event_id or ""

        try:
            event_name = record.get("eventName")
            if event_name != "INSERT":
                logger.debug("Skipping non-INSERT stream record", extra={"eventName": event_name})
                continue

            raw_image = dynamodb_data.get("NewImage")
            if not raw_image:
                continue

            unmarshalled = _unmarshall_image(raw_image)
            pk = str(unmarshalled.get("PK", ""))
            sk = str(unmarshalled.get("SK", ""))

            if pk.startswith("DISPATCH#") and sk == "METADATA":
                _publish_dispatch_outbox(unmarshalled)
            elif sk.startswith("MOVEMENT#"):
                _process_movement_projection(unmarshalled, event_id)
            else:
                logger.debug("Skipping unrelated stream record", extra={"pk": pk, "sk": sk})
        except Exception as exc:
            logger.error(
                "Failed to process DynamoDB stream record; reporting partial batch failure",
                extra={"eventId": event_id, "itemIdentifier": item_identifier, "error": str(exc)},
            )
            batch_item_failures.append({"itemIdentifier": str(item_identifier)})

    flush_metrics()
    logger.info(
        "DynamoDB stream batch processing finished",
        extra={
            "totalRecords": len(records),
            "failedRecords": len(batch_item_failures),
        },
    )
    return {"batchItemFailures": batch_item_failures}
