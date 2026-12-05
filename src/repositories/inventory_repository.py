"""Inventory repository for single-table queries and atomic DynamoDB transactions."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional
from boto3.dynamodb.conditions import Attr, Key
from boto3.dynamodb.types import TypeSerializer
from botocore.exceptions import ClientError
from domain.errors import (
    CapacityExceededError,
    ConcurrencyConflictError,
    GodownNotFoundError,
    IdempotencyConflictError,
    InsufficientStockError,
)
from domain.models import (
    Dispatch,
    IdempotencyRecord,
    InventoryItem,
    MovementType,
    Receipt,
    StockMovement,
    format_sku,
)
from utils.dynamo_client import (
    from_dynamodb_value,
    get_dynamodb_client,
    get_table,
    get_table_name,
    strip_table_keys,
    to_dynamodb_value,
)
from utils.logger import logger

_serializer = TypeSerializer()


def _serialize_map(data: dict[str, Any]) -> dict[str, Any]:
    converted = to_dynamodb_value(data)
    return {k: _serializer.serialize(v) for k, v in converted.items()}


class InventoryRepository:
    def get_inventory_item(
        self,
        godown_id: str,
        commodity: str,
        variety: str,
    ) -> Optional[InventoryItem]:
        result = get_table().get_item(
            Key={
                "PK": f"GODOWN#{godown_id}",
                "SK": f"INVENTORY#{commodity.upper()}#{variety.upper()}",
            }
        )
        item = result.get("Item")
        if not item:
            return None
        return InventoryItem(**strip_table_keys(item))

    def list_inventory_by_godown(self, godown_id: str) -> list[InventoryItem]:
        result = get_table().query(
            KeyConditionExpression=Key("PK").eq(f"GODOWN#{godown_id}")
            & Key("SK").begins_with("INVENTORY#")
        )
        items = result.get("Items") or []
        return [InventoryItem(**strip_table_keys(item)) for item in items]

    def list_movements_by_godown(
        self,
        godown_id: str,
        limit: int = 50,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        movement_type: Optional[MovementType] = None,
    ) -> list[StockMovement]:
        if start_time and end_time:
            key_condition = Key("PK").eq(f"GODOWN#{godown_id}") & Key("SK").between(
                f"MOVEMENT#{start_time}", f"MOVEMENT#{end_time}#\uffff"
            )
        elif start_time:
            key_condition = Key("PK").eq(f"GODOWN#{godown_id}") & Key("SK").gte(
                f"MOVEMENT#{start_time}"
            )
        else:
            key_condition = Key("PK").eq(f"GODOWN#{godown_id}") & Key("SK").begins_with(
                "MOVEMENT#"
            )

        query_kwargs: dict[str, Any] = {
            "KeyConditionExpression": key_condition,
            "ScanIndexForward": False,
        }

        if movement_type:
            if movement_type in ("RECEIPT", "GOODS_RECEIPT"):
                query_kwargs["FilterExpression"] = Attr("type").is_in(["RECEIPT", "GOODS_RECEIPT"])
            else:
                query_kwargs["FilterExpression"] = Attr("type").eq(movement_type)
        else:
            query_kwargs["Limit"] = limit

        collected: list[StockMovement] = []
        last_evaluated_key = None

        while len(collected) < limit:
            if last_evaluated_key is not None:
                query_kwargs["ExclusiveStartKey"] = last_evaluated_key
            result = get_table().query(**query_kwargs)
            items = result.get("Items") or []
            collected.extend(StockMovement(**strip_table_keys(item)) for item in items)
            last_evaluated_key = result.get("LastEvaluatedKey")
            if not last_evaluated_key or not movement_type:
                break

        return collected[:limit]

    def get_receipt_by_id(self, receipt_id: str) -> Optional[Receipt]:
        result = get_table().get_item(
            Key={
                "PK": f"RECEIPT#{receipt_id}",
                "SK": "METADATA",
            }
        )
        item = result.get("Item")
        if not item:
            return None
        return Receipt(**strip_table_keys(item))

    def execute_inward_receipt_transaction(
        self,
        receipt: Receipt,
        movement: StockMovement,
        idempotency_record: Optional[IdempotencyRecord] = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        table_name = get_table_name()
        commodity_upper = receipt.commodity.upper()
        variety_upper = receipt.variety.upper()
        sku = (receipt.sku or format_sku(receipt.commodity, receipt.variety)).upper()

        receipt_item: dict[str, Any] = {
            "PK": f"RECEIPT#{receipt.receiptId}",
            "SK": "METADATA",
            "receiptId": receipt.receiptId,
            "godownId": receipt.godownId,
            "commodity": receipt.commodity,
            "variety": receipt.variety,
            "sku": sku,
            "quantityKg": receipt.quantityKg,
            "supplierId": receipt.supplierId,
            "vehicleNumber": receipt.vehicleNumber,
            "receivedAt": receipt.receivedAt,
            "status": receipt.status,
        }
        if receipt.grossWeightKg is not None:
            receipt_item["grossWeightKg"] = receipt.grossWeightKg
        if receipt.tareWeightKg is not None:
            receipt_item["tareWeightKg"] = receipt.tareWeightKg
        if receipt.netWeightKg is not None:
            receipt_item["netWeightKg"] = receipt.netWeightKg

        transact_items: list[dict[str, Any]] = [
            {
                "Update": {
                    "TableName": table_name,
                    "Key": _serialize_map({"PK": f"GODOWN#{receipt.godownId}", "SK": "METADATA"}),
                    "UpdateExpression": (
                        "SET currentStockKg = currentStockKg + :qty, "
                        "availableCapacityKg = availableCapacityKg - :qty, "
                        "updatedAt = :now"
                    ),
                    "ConditionExpression": "attribute_exists(PK) AND availableCapacityKg >= :qty",
                    "ExpressionAttributeValues": _serialize_map(
                        {":qty": receipt.quantityKg, ":now": now}
                    ),
                }
            },
            {
                "Put": {
                    "TableName": table_name,
                    "Item": _serialize_map(receipt_item),
                    "ConditionExpression": "attribute_not_exists(PK)",
                }
            },
            {
                "Put": {
                    "TableName": table_name,
                    "Item": _serialize_map(
                        {
                            "PK": f"GODOWN#{movement.godownId}",
                            "SK": f"MOVEMENT#{movement.timestamp}#{movement.movementId}",
                            "movementId": movement.movementId,
                            "godownId": movement.godownId,
                            "type": movement.type,
                            "commodity": movement.commodity,
                            "variety": movement.variety,
                            "sku": (movement.sku or format_sku(movement.commodity, movement.variety)).upper(),
                            "quantityKg": movement.quantityKg,
                            "referenceId": movement.referenceId,
                            "timestamp": movement.timestamp,
                        }
                    ),
                    "ConditionExpression": "attribute_not_exists(PK) AND attribute_not_exists(SK)",
                }
            },
            {
                "Update": {
                    "TableName": table_name,
                    "Key": _serialize_map(
                        {
                            "PK": f"GODOWN#{receipt.godownId}",
                            "SK": f"INVENTORY#{commodity_upper}#{variety_upper}",
                        }
                    ),
                    "UpdateExpression": (
                        "SET quantityKg = if_not_exists(quantityKg, :zero) + :qty, "
                        "reservedQuantityKg = if_not_exists(reservedQuantityKg, :zero), "
                        "commodity = :commodity, variety = :variety, sku = :sku, "
                        "godownId = :godownId, updatedAt = :now"
                    ),
                    "ExpressionAttributeValues": _serialize_map(
                        {
                            ":qty": receipt.quantityKg,
                            ":zero": 0,
                            ":commodity": receipt.commodity,
                            ":variety": receipt.variety,
                            ":sku": sku,
                            ":godownId": receipt.godownId,
                            ":now": now,
                        }
                    ),
                }
            },
        ]

        if idempotency_record:
            transact_items.append(
                {
                    "Put": {
                        "TableName": table_name,
                        "Item": _serialize_map(
                            {
                                "PK": f"IDEMPOTENCY#{idempotency_record.idempotencyKey}",
                                "SK": "RECORD",
                                "idempotencyKey": idempotency_record.idempotencyKey,
                                "responseCode": idempotency_record.responseCode,
                                "responseBody": idempotency_record.responseBody,
                                "createdAt": idempotency_record.createdAt,
                                "ttl": idempotency_record.ttl,
                            }
                        ),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
            )

        try:
            get_dynamodb_client().transact_write_items(TransactItems=transact_items)
            logger.info(
                "Inward receipt transaction completed successfully",
                extra={
                    "receiptId": receipt.receiptId,
                    "godownId": receipt.godownId,
                    "quantityKg": receipt.quantityKg,
                },
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                reasons = exc.response.get("CancellationReasons") or []
                logger.warning("Inward receipt transaction canceled", extra={"cancellationReasons": reasons})
                if len(reasons) > 0 and reasons[0].get("Code") == "ConditionalCheckFailed":
                    godown_res = get_table().get_item(
                        Key={"PK": f"GODOWN#{receipt.godownId}", "SK": "METADATA"}
                    )
                    godown_item = godown_res.get("Item")
                    if not godown_item:
                        raise GodownNotFoundError(receipt.godownId) from exc
                    available_kg = from_dynamodb_value(godown_item.get("availableCapacityKg", Decimal(0)))
                    raise CapacityExceededError(
                        receipt.godownId, receipt.quantityKg, available_kg
                    ) from exc
                if idempotency_record and len(reasons) > 4 and reasons[4].get("Code") == "ConditionalCheckFailed":
                    raise IdempotencyConflictError(idempotency_record.idempotencyKey) from exc
                raise ConcurrencyConflictError(
                    "Transaction cancelled due to concurrent conflict. Please retry."
                ) from exc
            raise

    def execute_outward_dispatch_transaction(
        self,
        dispatch: Dispatch,
        movement: StockMovement,
        idempotency_record: Optional[IdempotencyRecord] = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        table_name = get_table_name()
        commodity_upper = dispatch.commodity.upper()
        variety_upper = dispatch.variety.upper()
        sku = (dispatch.sku or format_sku(dispatch.commodity, dispatch.variety)).upper()

        transact_items: list[dict[str, Any]] = [
            {
                "Update": {
                    "TableName": table_name,
                    "Key": _serialize_map(
                        {
                            "PK": f"GODOWN#{dispatch.godownId}",
                            "SK": f"INVENTORY#{commodity_upper}#{variety_upper}",
                        }
                    ),
                    "UpdateExpression": "SET quantityKg = quantityKg - :dispatchQty, updatedAt = :now",
                    "ConditionExpression": "attribute_exists(PK) AND quantityKg >= :dispatchQty",
                    "ExpressionAttributeValues": _serialize_map(
                        {":dispatchQty": dispatch.quantityKg, ":now": now}
                    ),
                }
            },
            {
                "Update": {
                    "TableName": table_name,
                    "Key": _serialize_map({"PK": f"GODOWN#{dispatch.godownId}", "SK": "METADATA"}),
                    "UpdateExpression": (
                        "SET currentStockKg = currentStockKg - :dispatchQty, "
                        "availableCapacityKg = availableCapacityKg + :dispatchQty, "
                        "updatedAt = :now"
                    ),
                    "ConditionExpression": "attribute_exists(PK) AND currentStockKg >= :dispatchQty",
                    "ExpressionAttributeValues": _serialize_map(
                        {":dispatchQty": dispatch.quantityKg, ":now": now}
                    ),
                }
            },
            {
                "Put": {
                    "TableName": table_name,
                    "Item": _serialize_map(
                        {
                            "PK": f"DISPATCH#{dispatch.dispatchId}",
                            "SK": "METADATA",
                            "GSI1PK": f"GODOWN#{dispatch.godownId}",
                            "GSI1SK": f"STATUS#PENDING#DATE#{dispatch.createdAt}",
                            "dispatchId": dispatch.dispatchId,
                            "godownId": dispatch.godownId,
                            "commodity": dispatch.commodity,
                            "variety": dispatch.variety,
                            "sku": sku,
                            "quantityKg": dispatch.quantityKg,
                            "buyerId": dispatch.buyerId,
                            "vehicleNumber": dispatch.vehicleNumber,
                            "status": dispatch.status,
                            "createdAt": dispatch.createdAt,
                        }
                    ),
                    "ConditionExpression": "attribute_not_exists(PK)",
                }
            },
            {
                "Put": {
                    "TableName": table_name,
                    "Item": _serialize_map(
                        {
                            "PK": f"GODOWN#{movement.godownId}",
                            "SK": f"MOVEMENT#{movement.timestamp}#{movement.movementId}",
                            "movementId": movement.movementId,
                            "godownId": movement.godownId,
                            "type": movement.type,
                            "commodity": movement.commodity,
                            "variety": movement.variety,
                            "sku": (movement.sku or format_sku(movement.commodity, movement.variety)).upper(),
                            "quantityKg": movement.quantityKg,
                            "referenceId": movement.referenceId,
                            "timestamp": movement.timestamp,
                        }
                    ),
                    "ConditionExpression": "attribute_not_exists(PK) AND attribute_not_exists(SK)",
                }
            },
        ]

        if idempotency_record:
            transact_items.append(
                {
                    "Put": {
                        "TableName": table_name,
                        "Item": _serialize_map(
                            {
                                "PK": f"IDEMPOTENCY#{idempotency_record.idempotencyKey}",
                                "SK": "RECORD",
                                "idempotencyKey": idempotency_record.idempotencyKey,
                                "responseCode": idempotency_record.responseCode,
                                "responseBody": idempotency_record.responseBody,
                                "createdAt": idempotency_record.createdAt,
                                "ttl": idempotency_record.ttl,
                            }
                        ),
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                }
            )

        try:
            get_dynamodb_client().transact_write_items(TransactItems=transact_items)
            logger.info(
                "Outward dispatch transaction completed successfully",
                extra={
                    "dispatchId": dispatch.dispatchId,
                    "godownId": dispatch.godownId,
                    "quantityKg": dispatch.quantityKg,
                },
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "TransactionCanceledException":
                reasons = exc.response.get("CancellationReasons") or []
                logger.warning("Outward dispatch transaction canceled", extra={"cancellationReasons": reasons})
                if len(reasons) > 0 and reasons[0].get("Code") == "ConditionalCheckFailed":
                    godown_res = get_table().get_item(
                        Key={"PK": f"GODOWN#{dispatch.godownId}", "SK": "METADATA"}
                    )
                    if not godown_res.get("Item"):
                        raise GodownNotFoundError(dispatch.godownId) from exc
                    inv = self.get_inventory_item(
                        dispatch.godownId, dispatch.commodity, dispatch.variety
                    )
                    available_stock = inv.quantityKg if inv else Decimal(0)
                    raise InsufficientStockError(
                        dispatch.godownId,
                        dispatch.commodity,
                        dispatch.variety,
                        dispatch.quantityKg,
                        available_stock,
                    ) from exc
                if len(reasons) > 1 and reasons[1].get("Code") == "ConditionalCheckFailed":
                    raise GodownNotFoundError(dispatch.godownId) from exc
                if idempotency_record and len(reasons) > 4 and reasons[4].get("Code") == "ConditionalCheckFailed":
                    raise IdempotencyConflictError(idempotency_record.idempotencyKey) from exc
                raise ConcurrencyConflictError(
                    "Dispatch transaction failed due to concurrent modification conflict."
                ) from exc
            raise


inventory_repository = InventoryRepository()
