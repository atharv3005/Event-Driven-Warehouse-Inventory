"""Dispatch repository for DynamoDB single-table & GSI1 queries."""

from datetime import datetime, timezone
from typing import Any, Optional
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from domain.errors import ConcurrencyConflictError, DispatchNotFoundError
from domain.models import Dispatch, DispatchStatus
from utils.dynamo_client import get_table, strip_table_keys
from utils.logger import logger


class DispatchRepository:
    def get_dispatch_by_id(self, dispatch_id: str) -> Optional[Dispatch]:
        result = get_table().get_item(
            Key={
                "PK": f"DISPATCH#{dispatch_id}",
                "SK": "METADATA",
            }
        )
        item = result.get("Item")
        if not item:
            return None
        return Dispatch(**strip_table_keys(item))

    def update_dispatch_status(
        self,
        dispatch_id: str,
        status: DispatchStatus,
        processed_at: Optional[str] = None,
        failure_reason: Optional[str] = None,
        expected_status: Optional[DispatchStatus] = None,
    ) -> Dispatch:
        existing = self.get_dispatch_by_id(dispatch_id)
        if not existing:
            raise DispatchNotFoundError(dispatch_id)

        new_gsi1_sk = f"STATUS#{status}#DATE#{existing.createdAt}"
        now = processed_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        update_expr = "SET #status = :status, GSI1SK = :gsi1sk, processedAt = :processedAt"
        expr_names = {"#status": "status"}
        expr_values: dict[str, Any] = {
            ":status": status,
            ":gsi1sk": new_gsi1_sk,
            ":processedAt": now,
        }

        if failure_reason:
            update_expr += ", failureReason = :failureReason"
            expr_values[":failureReason"] = failure_reason

        update_kwargs: dict[str, Any] = {
            "Key": {
                "PK": f"DISPATCH#{dispatch_id}",
                "SK": "METADATA",
            },
            "UpdateExpression": update_expr,
            "ExpressionAttributeNames": expr_names,
            "ExpressionAttributeValues": expr_values,
            "ReturnValues": "ALL_NEW",
        }

        if expected_status is not None:
            update_kwargs["ConditionExpression"] = "attribute_exists(PK) AND #status = :expectedStatus"
            expr_values[":expectedStatus"] = expected_status

        logger.debug(
            "Updating dispatch status in DynamoDB",
            extra={"dispatchId": dispatch_id, "status": status, "newGsi1Sk": new_gsi1_sk},
        )

        try:
            result = get_table().update_item(**update_kwargs)
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise ConcurrencyConflictError(
                    f"Dispatch '{dispatch_id}' status changed concurrently before updating to '{status}'."
                ) from exc
            raise

        attrs = result.get("Attributes") or {}
        return Dispatch(**strip_table_keys(attrs))

    def list_dispatches_by_godown_and_status(
        self,
        godown_id: str,
        status: Optional[DispatchStatus] = None,
        limit: int = 50,
    ) -> list[Dispatch]:
        key_condition = Key("GSI1PK").eq(f"GODOWN#{godown_id}")
        if status:
            key_condition = key_condition & Key("GSI1SK").begins_with(f"STATUS#{status}")

        result = get_table().query(
            IndexName="GSI1",
            KeyConditionExpression=key_condition,
            ScanIndexForward=False,
            Limit=limit,
        )
        items = result.get("Items") or []
        return [Dispatch(**strip_table_keys(item)) for item in items]


dispatch_repository = DispatchRepository()
