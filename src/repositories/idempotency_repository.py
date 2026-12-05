"""Idempotency repository for DynamoDB TTL lock records."""

from typing import Optional
from domain.models import IdempotencyRecord
from utils.dynamo_client import get_table, strip_table_keys, to_dynamodb_value
from utils.logger import logger


class IdempotencyRepository:
    def get_idempotency_record(self, key: str) -> Optional[IdempotencyRecord]:
        result = get_table().get_item(
            Key={
                "PK": f"IDEMPOTENCY#{key}",
                "SK": "RECORD",
            }
        )
        item = result.get("Item")
        if not item:
            return None
        return IdempotencyRecord(**strip_table_keys(item))

    def save_idempotency_record(self, record: IdempotencyRecord) -> None:
        logger.debug("Saving idempotency record", extra={"key": record.idempotencyKey})
        get_table().put_item(
            Item=to_dynamodb_value(
                {
                    "PK": f"IDEMPOTENCY#{record.idempotencyKey}",
                    "SK": "RECORD",
                    **record.model_dump(),
                }
            )
        )


idempotency_repository = IdempotencyRepository()
