"""Godown repository for DynamoDB single-table access."""

from typing import Optional
from boto3.dynamodb.conditions import Attr
from domain.models import Godown
from utils.dynamo_client import get_table, strip_table_keys, to_dynamodb_value
from utils.logger import logger


class GodownRepository:
    def create_godown(self, godown: Godown) -> Godown:
        item = to_dynamodb_value(
            {
                "PK": f"GODOWN#{godown.godownId}",
                "SK": "METADATA",
                **godown.model_dump(),
            }
        )
        logger.debug("Creating godown record", extra={"godownId": godown.godownId})
        get_table().put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(PK) AND attribute_not_exists(SK)",
        )
        return godown

    def get_godown_by_id(self, godown_id: str) -> Optional[Godown]:
        result = get_table().get_item(
            Key={
                "PK": f"GODOWN#{godown_id}",
                "SK": "METADATA",
            }
        )
        item = result.get("Item")
        if not item:
            return None
        return Godown(**strip_table_keys(item))

    def list_godowns(self) -> list[Godown]:
        result = get_table().scan(
            FilterExpression=Attr("SK").eq("METADATA") & Attr("PK").begins_with("GODOWN#")
        )
        items = result.get("Items") or []
        return [Godown(**strip_table_keys(item)) for item in items]


godown_repository = GodownRepository()
