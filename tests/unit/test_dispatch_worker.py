"""Unit tests for SQS dispatch worker using moto (mirrors dispatchWorker.test.ts + idempotency)."""

from datetime import datetime, timezone
from decimal import Decimal
import json
from handlers.dispatch_worker import handler


class TestDispatchWorker:
    def test_process_valid_sqs_dispatch_messages_and_mark_processed(self, mocked_aws, lambda_context):
        created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        mocked_aws["table"].put_item(
            Item={
                "PK": "DISPATCH#DSP-TEST-001",
                "SK": "METADATA",
                "GSI1PK": "GODOWN#GDN-TEST-01",
                "GSI1SK": f"STATUS#PENDING#DATE#{created_at}",
                "dispatchId": "DSP-TEST-001",
                "godownId": "GDN-TEST-01",
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "quantityKg": 10000,
                "buyerId": "BUYER-001",
                "vehicleNumber": "PB-10-AZ-1111",
                "status": "PENDING",
                "createdAt": created_at,
            }
        )

        job_payload = {
            "dispatchId": "DSP-TEST-001",
            "godownId": "GDN-TEST-01",
            "commodity": "WHEAT",
            "variety": "SHARBATI",
            "quantityKg": 10000,
            "buyerId": "BUYER-001",
            "vehicleNumber": "PB-10-AZ-1111",
            "timestamp": created_at,
        }

        event = {
            "Records": [
                {
                    "messageId": "msg-001",
                    "receiptHandle": "rh-001",
                    "body": json.dumps(job_payload),
                    "attributes": {"ApproximateReceiveCount": "1"},
                    "eventSource": "aws:sqs",
                }
            ]
        }

        response = handler(event, lambda_context)
        assert response["batchItemFailures"] == []

        updated = mocked_aws["table"].get_item(
            Key={"PK": "DISPATCH#DSP-TEST-001", "SK": "METADATA"}
        )["Item"]
        assert updated["status"] == "PROCESSED"

    def test_process_decimal_dispatch_message_and_emit_metrics(
        self, mocked_aws, lambda_context, capsys
    ):
        created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        mocked_aws["table"].put_item(
            Item={
                "PK": "DISPATCH#DSP-DEC-001",
                "SK": "METADATA",
                "GSI1PK": "GODOWN#GDN-DEC-01",
                "GSI1SK": f"STATUS#PENDING#DATE#{created_at}",
                "dispatchId": "DSP-DEC-001",
                "godownId": "GDN-DEC-01",
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "quantityKg": Decimal("350.15"),
                "buyerId": "BUYER-01",
                "vehicleNumber": "MH-01-CC-3333",
                "status": "PENDING",
                "createdAt": created_at,
            }
        )

        event = {
            "Records": [
                {
                    "messageId": "msg-dec-001",
                    "receiptHandle": "rh-dec-001",
                    "body": json.dumps(
                        {
                            "dispatchId": "DSP-DEC-001",
                            "godownId": "GDN-DEC-01",
                            "commodity": "WHEAT",
                            "variety": "SHARBATI",
                            "quantityKg": 350.15,
                            "buyerId": "BUYER-01",
                            "vehicleNumber": "MH-01-CC-3333",
                            "timestamp": created_at,
                        }
                    ),
                    "attributes": {"ApproximateReceiveCount": "1"},
                    "eventSource": "aws:sqs",
                }
            ]
        }

        res = handler(event, lambda_context)
        assert res["batchItemFailures"] == []
        out = capsys.readouterr().out
        assert "DispatchFulfillmentKg" in out
        assert "350.15" in out
        updated = mocked_aws["table"].get_item(
            Key={"PK": "DISPATCH#DSP-DEC-001", "SK": "METADATA"}
        )["Item"]
        assert updated["status"] == "PROCESSED"

    def test_duplicate_sqs_message_is_idempotent_without_double_metrics(
        self, mocked_aws, lambda_context, capsys
    ):
        created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        mocked_aws["table"].put_item(
            Item={
                "PK": "DISPATCH#DSP-DUP-001",
                "SK": "METADATA",
                "GSI1PK": "GODOWN#GDN-TEST-01",
                "GSI1SK": f"STATUS#PROCESSED#DATE#{created_at}",
                "dispatchId": "DSP-DUP-001",
                "godownId": "GDN-TEST-01",
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "quantityKg": 10000,
                "buyerId": "BUYER-001",
                "vehicleNumber": "PB-10-AZ-1111",
                "status": "PROCESSED",
                "createdAt": created_at,
                "processedAt": created_at,
            }
        )

        job_payload = {
            "dispatchId": "DSP-DUP-001",
            "godownId": "GDN-TEST-01",
            "commodity": "WHEAT",
            "variety": "SHARBATI",
            "quantityKg": 10000,
            "buyerId": "BUYER-001",
            "vehicleNumber": "PB-10-AZ-1111",
            "timestamp": created_at,
        }

        event = {
            "Records": [
                {
                    "messageId": "msg-dup-001",
                    "receiptHandle": "rh-dup-001",
                    "body": json.dumps(job_payload),
                    "attributes": {"ApproximateReceiveCount": "2"},
                    "eventSource": "aws:sqs",
                }
            ]
        }

        response = handler(event, lambda_context)
        assert response["batchItemFailures"] == []
        captured = capsys.readouterr()
        assert "DispatchesProcessed" not in captured.out

    def test_capture_batch_item_failures_for_poison_pills(self, mocked_aws, lambda_context):
        event = {
            "Records": [
                {
                    "messageId": "malformed-msg-001",
                    "receiptHandle": "rh-002",
                    "body": "INVALID JSON STRING {{{",
                    "attributes": {"ApproximateReceiveCount": "1"},
                    "eventSource": "aws:sqs",
                }
            ]
        }

        response = handler(event, lambda_context)
        assert len(response["batchItemFailures"]) == 1
        assert response["batchItemFailures"][0]["itemIdentifier"] == "malformed-msg-001"

    def test_concurrent_worker_condition_conflict_handled_idempotently(
        self, mocked_aws, lambda_context, monkeypatch, capsys
    ):
        from domain.errors import ConcurrencyConflictError
        from services.dispatch_service import dispatch_service

        created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        mocked_aws["table"].put_item(
            Item={
                "PK": "DISPATCH#DSP-RACE-001",
                "SK": "METADATA",
                "GSI1PK": "GODOWN#GDN-TEST-01",
                "GSI1SK": f"STATUS#PENDING#DATE#{created_at}",
                "dispatchId": "DSP-RACE-001",
                "godownId": "GDN-TEST-01",
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "quantityKg": 10000,
                "buyerId": "BUYER-001",
                "vehicleNumber": "PB-10-AZ-1111",
                "status": "PENDING",
                "createdAt": created_at,
            }
        )

        # Simulate another worker winning the race right before update_dispatch_status runs
        orig_update = dispatch_service.dispatch_repo.update_dispatch_status

        def race_update(*args, **kwargs):
            mocked_aws["table"].update_item(
                Key={"PK": "DISPATCH#DSP-RACE-001", "SK": "METADATA"},
                UpdateExpression="SET #s = :p",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":p": "PROCESSED"},
            )
            return orig_update(*args, **kwargs)

        monkeypatch.setattr(dispatch_service.dispatch_repo, "update_dispatch_status", race_update)

        job_payload = {
            "dispatchId": "DSP-RACE-001",
            "godownId": "GDN-TEST-01",
            "commodity": "WHEAT",
            "variety": "SHARBATI",
            "quantityKg": 10000,
            "buyerId": "BUYER-001",
            "vehicleNumber": "PB-10-AZ-1111",
            "timestamp": created_at,
        }
        event = {
            "Records": [
                {
                    "messageId": "msg-race-001",
                    "receiptHandle": "rh-race-001",
                    "body": json.dumps(job_payload),
                    "attributes": {"ApproximateReceiveCount": "1"},
                    "eventSource": "aws:sqs",
                }
            ]
        }

        response = handler(event, lambda_context)
        assert response["batchItemFailures"] == []
        assert "DispatchesProcessed" not in capsys.readouterr().out
