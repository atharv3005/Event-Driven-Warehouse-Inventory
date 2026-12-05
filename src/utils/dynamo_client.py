"""DynamoDB client and Decimal/item conversion helpers."""

from decimal import Decimal
import os
from typing import Any
import boto3

DEFAULT_TABLE_NAME = "GrainOS-InventoryTable"


def get_table_name() -> str:
    return os.environ.get("TABLE_NAME") or DEFAULT_TABLE_NAME


def get_region() -> str:
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "ap-southeast-2"


def get_dynamodb_resource() -> Any:
    return boto3.resource("dynamodb", region_name=get_region())


def get_dynamodb_client() -> Any:
    return boto3.client("dynamodb", region_name=get_region())


def get_table() -> Any:
    return get_dynamodb_resource().Table(get_table_name())


def to_dynamodb_value(value: Any) -> Any:
    """Recursively convert floats to Decimal for DynamoDB compatibility."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, dict):
        return {k: to_dynamodb_value(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [to_dynamodb_value(v) for v in value]
    return value


def from_dynamodb_value(value: Any) -> Any:
    """Recursively convert DynamoDB Decimals back to int or float."""
    if isinstance(value, Decimal):
        if value == int(value):
            return int(value)
        return float(value)
    if isinstance(value, dict):
        return {k: from_dynamodb_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [from_dynamodb_value(v) for v in value]
    return value


def strip_table_keys(item: dict[str, Any]) -> dict[str, Any]:
    """Remove single-table routing keys and convert Decimals."""
    cleaned = {
        k: v
        for k, v in item.items()
        if k not in ("PK", "SK", "GSI1PK", "GSI1SK")
    }
    return from_dynamodb_value(cleaned)
