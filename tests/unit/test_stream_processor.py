"""Unit tests for DynamoDB stream processor using moto (mirrors streamProcessor.test.ts + outbox & dedup)."""

from decimal import Decimal
import json
import handlers.stream_processor as sp_module
from handlers.stream_processor import handler


class TestStreamProcessor:
    def test_process_insert_event_and_audit_consistency(self, mocked_aws, lambda_context):
        sp_module._processed_event_ids.clear()
        mocked_aws["table"].put_item(
            Item={
                "PK": "GODOWN#GDN-TEST-01",
                "SK": "METADATA",
                "godownId": "GDN-TEST-01",
                "name": "Godown 1",
                "location": "Punjab",
                "capacityKg": 100000,
                "currentStockKg": 40000,
                "availableCapacityKg": 60000,
                "createdAt": "2026-09-02T09:00:00Z",
                "updatedAt": "2026-09-02T10:00:00Z",
            }
        )

        stream_event = {
            "Records": [
                {
                    "eventID": "evt-seq-001",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "1001",
                        "NewImage": {
                            "PK": {"S": "GODOWN#GDN-TEST-01"},
                            "SK": {"S": "MOVEMENT#2026-09-02T10:00:00Z#MOV-001"},
                            "movementId": {"S": "MOV-001"},
                            "godownId": {"S": "GDN-TEST-01"},
                            "type": {"S": "RECEIPT"},
                            "commodity": {"S": "WHEAT"},
                            "variety": {"S": "SHARBATI"},
                            "quantityKg": {"N": "20000"},
                            "referenceId": {"S": "RCP-001"},
                            "timestamp": {"S": "2026-09-02T10:00:00Z"},
                        },
                    },
                }
            ]
        }

        res = handler(stream_event, lambda_context)
        assert res["batchItemFailures"] == []

    def test_ignore_non_insert_stream_records(self, mocked_aws, lambda_context):
        sp_module._processed_event_ids.clear()
        stream_event = {
            "Records": [
                {
                    "eventID": "evt-seq-002",
                    "eventName": "MODIFY",
                    "dynamodb": {
                        "SequenceNumber": "1002",
                        "Keys": {
                            "PK": {"S": "GODOWN#GDN-TEST-01"},
                            "SK": {"S": "METADATA"},
                        },
                    },
                }
            ]
        }
        res = handler(stream_event, lambda_context)
        assert res["batchItemFailures"] == []

    def test_ignore_non_dispatch_non_movement_insert_records(self, mocked_aws, lambda_context, capsys):
        sp_module._processed_event_ids.clear()
        stream_event = {
            "Records": [
                {
                    "eventID": "evt-rcp-ignored-001",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "1002b",
                        "NewImage": {
                            "PK": {"S": "RECEIPT#RCP-999"},
                            "SK": {"S": "METADATA"},
                            "receiptId": {"S": "RCP-999"},
                            "godownId": {"S": "GDN-TEST-01"},
                            "status": {"S": "RECEIVED"},
                        },
                    },
                }
            ]
        }
        res = handler(stream_event, lambda_context)
        assert res["batchItemFailures"] == []
        msgs = mocked_aws["sqs_client"].receive_message(
            QueueUrl=mocked_aws["queue_url"], MaxNumberOfMessages=10
        ).get("Messages", [])
        assert msgs == []
        captured = capsys.readouterr()
        assert "StockMovementEvents" not in captured.out

    def test_detect_and_log_aggregate_capacity_inconsistencies(
        self, mocked_aws, lambda_context, capsys
    ):
        sp_module._processed_event_ids.clear()
        mocked_aws["table"].put_item(
            Item={
                "PK": "GODOWN#GDN-TEST-01",
                "SK": "METADATA",
                "godownId": "GDN-TEST-01",
                "name": "Godown 1",
                "location": "Punjab",
                "capacityKg": 100000,
                "currentStockKg": 60000,
                "availableCapacityKg": 50000,
                "createdAt": "2026-09-02T09:00:00Z",
                "updatedAt": "2026-09-02T12:00:00Z",
            }
        )

        stream_event = {
            "Records": [
                {
                    "eventID": "evt-seq-003",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "1003",
                        "NewImage": {
                            "PK": {"S": "GODOWN#GDN-TEST-01"},
                            "SK": {"S": "MOVEMENT#2026-09-02T12:00:00Z#MOV-002"},
                            "movementId": {"S": "MOV-002"},
                            "godownId": {"S": "GDN-TEST-01"},
                            "type": {"S": "DISPATCH"},
                            "commodity": {"S": "RICE"},
                            "variety": {"S": "BASMATI"},
                            "quantityKg": {"N": "5000"},
                            "referenceId": {"S": "DSP-001"},
                            "timestamp": {"S": "2026-09-02T12:00:00Z"},
                        },
                    },
                }
            ]
        }

        res = handler(stream_event, lambda_context)
        assert res["batchItemFailures"] == []
        captured = capsys.readouterr()
        assert "CapacityInconsistencyDetected" in captured.out

    def test_publish_dispatch_outbox_to_sqs_on_dispatch_insert(self, mocked_aws, lambda_context):
        sp_module._processed_event_ids.clear()
        stream_event = {
            "Records": [
                {
                    "eventID": "evt-dsp-001",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "2001",
                        "NewImage": {
                            "PK": {"S": "DISPATCH#DSP-OUTBOX-1"},
                            "SK": {"S": "METADATA"},
                            "dispatchId": {"S": "DSP-OUTBOX-1"},
                            "godownId": {"S": "GDN-TEST-01"},
                            "commodity": {"S": "WHEAT"},
                            "variety": {"S": "SHARBATI"},
                            "quantityKg": {"N": "10000"},
                            "buyerId": {"S": "BUYER-01"},
                            "vehicleNumber": {"S": "HR-26-9999"},
                            "status": {"S": "PENDING"},
                            "createdAt": {"S": "2026-09-02T12:00:00Z"},
                        },
                    },
                }
            ]
        }

        res = handler(stream_event, lambda_context)
        assert res["batchItemFailures"] == []

        msgs = mocked_aws["sqs_client"].receive_message(
            QueueUrl=mocked_aws["queue_url"], MaxNumberOfMessages=10
        ).get("Messages", [])
        assert len(msgs) == 1
        assert json.loads(msgs[0]["Body"])["dispatchId"] == "DSP-OUTBOX-1"

    def test_report_partial_batch_failure_when_sqs_send_fails(
        self, mocked_aws, lambda_context, monkeypatch
    ):
        sp_module._processed_event_ids.clear()
        monkeypatch.setenv("DISPATCH_QUEUE_URL", "")
        stream_event = {
            "Records": [
                {
                    "eventID": "evt-mov-ok-1",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "3001",
                        "NewImage": {
                            "PK": {"S": "GODOWN#GDN-TEST-01"},
                            "SK": {"S": "MOVEMENT#2026-09-02T12:00:00Z#MOV-3001"},
                            "movementId": {"S": "MOV-3001"},
                            "godownId": {"S": "GDN-TEST-01"},
                            "type": {"S": "RECEIPT"},
                            "commodity": {"S": "WHEAT"},
                            "variety": {"S": "SHARBATI"},
                            "quantityKg": {"N": "5000"},
                            "referenceId": {"S": "RCP-3001"},
                            "timestamp": {"S": "2026-09-02T12:00:00Z"},
                        },
                    },
                },
                {
                    "eventID": "evt-dsp-fail-001",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "3002",
                        "NewImage": {
                            "PK": {"S": "DISPATCH#DSP-FAIL-1"},
                            "SK": {"S": "METADATA"},
                            "dispatchId": {"S": "DSP-FAIL-1"},
                            "godownId": {"S": "GDN-TEST-01"},
                            "commodity": {"S": "WHEAT"},
                            "variety": {"S": "SHARBATI"},
                            "quantityKg": {"N": "10000"},
                            "buyerId": {"S": "BUYER-01"},
                            "vehicleNumber": {"S": "HR-26-9999"},
                            "status": {"S": "PENDING"},
                            "createdAt": {"S": "2026-09-02T12:00:00Z"},
                        },
                    },
                },
            ]
        }

        res = handler(stream_event, lambda_context)
        assert res["batchItemFailures"] == [{"itemIdentifier": "3002"}]

    def test_duplicate_stream_record_does_not_double_count_movement_metrics(
        self, mocked_aws, lambda_context, capsys
    ):
        sp_module._processed_event_ids.clear()
        stream_event = {
            "Records": [
                {
                    "eventID": "evt-dup-mov-001",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "4001",
                        "NewImage": {
                            "PK": {"S": "GODOWN#GDN-TEST-01"},
                            "SK": {"S": "MOVEMENT#2026-09-02T12:00:00Z#MOV-4001"},
                            "movementId": {"S": "MOV-4001"},
                            "godownId": {"S": "GDN-TEST-01"},
                            "type": {"S": "RECEIPT"},
                            "commodity": {"S": "WHEAT"},
                            "variety": {"S": "SHARBATI"},
                            "quantityKg": {"N": "7000"},
                            "referenceId": {"S": "RCP-4001"},
                            "timestamp": {"S": "2026-09-02T12:00:00Z"},
                        },
                    },
                }
            ]
        }

        # First delivery emits EMF metric
        res1 = handler(stream_event, lambda_context)
        assert res1["batchItemFailures"] == []
        out1 = capsys.readouterr().out
        assert "StockMovementEvents" in out1

        # Simulate cold start (clear in-memory cache); DynamoDB marker still blocks duplicate metric
        sp_module._processed_event_ids.clear()
        res2 = handler(stream_event, lambda_context)
        assert res2["batchItemFailures"] == []
        out2 = capsys.readouterr().out
        assert "StockMovementEvents" not in out2

    def test_decimal_stock_movement_and_dispatch_outbox_with_exact_consistency_and_metrics(
        self, mocked_aws, lambda_context, capsys
    ):
        sp_module._processed_event_ids.clear()
        mocked_aws["table"].put_item(
            Item={
                "PK": "GODOWN#GDN-DEC-01",
                "SK": "METADATA",
                "godownId": "GDN-DEC-01",
                "name": "Decimal Godown",
                "location": "Punjab",
                "capacityKg": Decimal("1000"),
                "currentStockKg": Decimal("80.2"),
                "availableCapacityKg": Decimal("919.8"),
                "createdAt": "2026-09-02T09:00:00Z",
                "updatedAt": "2026-09-02T10:00:00Z",
            }
        )

        stream_event = {
            "Records": [
                {
                    "eventID": "evt-dec-mov-001",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "5001",
                        "NewImage": {
                            "PK": {"S": "GODOWN#GDN-DEC-01"},
                            "SK": {"S": "MOVEMENT#2026-09-02T10:00:00Z#MOV-DEC-001"},
                            "movementId": {"S": "MOV-DEC-001"},
                            "godownId": {"S": "GDN-DEC-01"},
                            "type": {"S": "RECEIPT"},
                            "commodity": {"S": "WHEAT"},
                            "variety": {"S": "SHARBATI"},
                            "quantityKg": {"N": "80.2"},
                            "referenceId": {"S": "RCP-DEC-001"},
                            "timestamp": {"S": "2026-09-02T10:00:00Z"},
                        },
                    },
                },
                {
                    "eventID": "evt-dec-dsp-001",
                    "eventName": "INSERT",
                    "dynamodb": {
                        "SequenceNumber": "5002",
                        "NewImage": {
                            "PK": {"S": "DISPATCH#DSP-DEC-OUTBOX"},
                            "SK": {"S": "METADATA"},
                            "dispatchId": {"S": "DSP-DEC-OUTBOX"},
                            "godownId": {"S": "GDN-DEC-01"},
                            "commodity": {"S": "WHEAT"},
                            "variety": {"S": "SHARBATI"},
                            "quantityKg": {"N": "19.75"},
                            "buyerId": {"S": "BUYER-01"},
                            "vehicleNumber": {"S": "HR-26-9999"},
                            "status": {"S": "PENDING"},
                            "createdAt": {"S": "2026-09-02T10:05:00Z"},
                        },
                    },
                },
            ]
        }

        res = handler(stream_event, lambda_context)
        assert res["batchItemFailures"] == []

        out = capsys.readouterr().out
        assert "StreamInwardReceivedKg" in out
        assert "80.2" in out
        assert "GodownUtilizationPct" in out
        assert "CapacityInconsistencyDetected" not in out

        msgs = mocked_aws["sqs_client"].receive_message(
            QueueUrl=mocked_aws["queue_url"], MaxNumberOfMessages=10
        ).get("Messages", [])
        assert len(msgs) == 1
        queued = json.loads(msgs[0]["Body"], parse_float=Decimal)
        assert queued["quantityKg"] == Decimal("19.75")
