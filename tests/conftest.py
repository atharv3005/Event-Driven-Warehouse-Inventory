"""Shared pytest and moto fixtures for GrainOS tests."""

from types import SimpleNamespace
import boto3
from moto import mock_aws
import pytest

TABLE_NAME = "GrainOS-InventoryTable"
QUEUE_NAME = "GrainOS-DispatchQueue"


@pytest.fixture
def lambda_context():
    return SimpleNamespace(
        function_name="TestFunction",
        memory_limit_in_mb=512,
        invoked_function_arn="arn:aws:lambda:us-east-1:123456789012:function:TestFunction",
        aws_request_id="mock-req-001",
    )


@pytest.fixture
def aws_env(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
    monkeypatch.setenv("AWS_REGION", "us-east-1")
    monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
    monkeypatch.setenv("POWERTOOLS_METRICS_NAMESPACE", "GrainOS/Inventory")
    monkeypatch.setenv("POWERTOOLS_SERVICE_NAME", "GrainOS-InventoryBackend")


@pytest.fixture
def mocked_aws(aws_env, monkeypatch):
    """Spin up moto DynamoDB table (with GSI1) and SQS queue for each test."""
    with mock_aws():
        dynamodb = boto3.client("dynamodb", region_name="us-east-1")
        dynamodb.create_table(
            TableName=TABLE_NAME,
            BillingMode="PAY_PER_REQUEST",
            AttributeDefinitions=[
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
                {"AttributeName": "GSI1PK", "AttributeType": "S"},
                {"AttributeName": "GSI1SK", "AttributeType": "S"},
            ],
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "GSI1",
                    "KeySchema": [
                        {"AttributeName": "GSI1PK", "KeyType": "HASH"},
                        {"AttributeName": "GSI1SK", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
        )

        sqs = boto3.client("sqs", region_name="us-east-1")
        queue = sqs.create_queue(QueueName=QUEUE_NAME)
        queue_url = queue["QueueUrl"]
        monkeypatch.setenv("DISPATCH_QUEUE_URL", queue_url)

        yield {
            "dynamodb_client": dynamodb,
            "dynamodb_resource": boto3.resource("dynamodb", region_name="us-east-1"),
            "table": boto3.resource("dynamodb", region_name="us-east-1").Table(TABLE_NAME),
            "sqs_client": sqs,
            "queue_url": queue_url,
        }
