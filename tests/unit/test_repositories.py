"""Unit tests for DynamoDB repositories using moto (mirrors repositories.test.ts)."""

from datetime import datetime, timezone
from decimal import Decimal
import pytest
from domain.errors import (
    CapacityExceededError,
    ConcurrencyConflictError,
    DispatchNotFoundError,
    GodownNotFoundError,
    InsufficientStockError,
)
from domain.models import (
    Dispatch,
    Godown,
    IdempotencyRecord,
    Receipt,
    StockMovement,
)
from repositories.dispatch_repository import DispatchRepository
from repositories.godown_repository import GodownRepository
from repositories.idempotency_repository import IdempotencyRepository
from repositories.inventory_repository import InventoryRepository


class TestGodownRepository:
    def test_list_all_godowns(self, mocked_aws):
        repo = GodownRepository()
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        repo.create_godown(
            Godown(
                godownId="GDN-1",
                name="Godown 1",
                location="Punjab",
                capacityKg=100000,
                currentStockKg=0,
                availableCapacityKg=100000,
                createdAt=now,
                updatedAt=now,
            )
        )
        godowns = repo.list_godowns()
        assert len(godowns) == 1
        assert godowns[0].godownId == "GDN-1"

    def test_return_empty_list_when_no_godowns(self, mocked_aws):
        repo = GodownRepository()
        assert repo.list_godowns() == []


class TestIdempotencyRepository:
    def test_save_and_retrieve_idempotency_record(self, mocked_aws):
        repo = IdempotencyRepository()
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        repo.save_idempotency_record(
            IdempotencyRecord(
                idempotencyKey="key-1",
                responseCode=200,
                responseBody="{}",
                createdAt=now,
                ttl=99999,
            )
        )
        record = repo.get_idempotency_record("key-1")
        assert record is not None
        assert record.idempotencyKey == "key-1"


class TestInventoryRepositoryTransactions:
    def test_list_movements_with_time_range_filters(self, mocked_aws):
        godown_repo = GodownRepository()
        inv_repo = InventoryRepository()
        now = "2026-09-02T10:00:00Z"
        godown_repo.create_godown(
            Godown(
                godownId="GDN-1",
                name="Godown 1",
                location="Punjab",
                capacityKg=100000,
                currentStockKg=0,
                availableCapacityKg=100000,
                createdAt=now,
                updatedAt=now,
            )
        )
        inv_repo.execute_inward_receipt_transaction(
            receipt=Receipt(
                receiptId="RCP-1",
                godownId="GDN-1",
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=1000,
                supplierId="SUP-1",
                vehicleNumber="PB-10",
                receivedAt=now,
                status="RECEIVED",
            ),
            movement=StockMovement(
                movementId="MOV-1",
                godownId="GDN-1",
                type="RECEIPT",
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=1000,
                referenceId="RCP-1",
                timestamp=now,
            ),
        )

        movements = inv_repo.list_movements_by_godown(
            "GDN-1",
            limit=10,
            start_time="2026-09-01T00:00:00Z",
            end_time="2026-09-03T00:00:00Z",
            movement_type="RECEIPT",
        )
        assert len(movements) == 1
        assert movements[0].movementId == "MOV-1"

    def test_transaction_canceled_on_receipt_capacity_check_failure(self, mocked_aws):
        godown_repo = GodownRepository()
        inv_repo = InventoryRepository()
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        godown_repo.create_godown(
            Godown(
                godownId="GDN-1",
                name="Small Godown",
                location="Punjab",
                capacityKg=10000,
                currentStockKg=0,
                availableCapacityKg=10000,
                createdAt=now,
                updatedAt=now,
            )
        )

        with pytest.raises(CapacityExceededError):
            inv_repo.execute_inward_receipt_transaction(
                receipt=Receipt(
                    receiptId="RCP-1",
                    godownId="GDN-1",
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=50000,
                    supplierId="SUP-1",
                    vehicleNumber="PB-10",
                    receivedAt=now,
                    status="RECEIVED",
                ),
                movement=StockMovement(
                    movementId="MOV-1",
                    godownId="GDN-1",
                    type="RECEIPT",
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=50000,
                    referenceId="RCP-1",
                    timestamp=now,
                ),
            )

    def test_transaction_canceled_on_dispatch_stock_check_failure(self, mocked_aws):
        godown_repo = GodownRepository()
        inv_repo = InventoryRepository()
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        godown_repo.create_godown(
            Godown(
                godownId="GDN-1",
                name="Godown 1",
                location="Punjab",
                capacityKg=100000,
                currentStockKg=0,
                availableCapacityKg=100000,
                createdAt=now,
                updatedAt=now,
            )
        )

        with pytest.raises(InsufficientStockError):
            inv_repo.execute_outward_dispatch_transaction(
                dispatch=Dispatch(
                    dispatchId="DSP-1",
                    godownId="GDN-1",
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=10000,
                    buyerId="BUY-1",
                    vehicleNumber="HR-26",
                    status="PENDING",
                    createdAt=now,
                ),
                movement=StockMovement(
                    movementId="MOV-1",
                    godownId="GDN-1",
                    type="DISPATCH",
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=10000,
                    referenceId="DSP-1",
                    timestamp=now,
                ),
            )

    def test_missing_godown_raises_godown_not_found_not_capacity_exceeded(self, mocked_aws):
        inv_repo = InventoryRepository()
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with pytest.raises(GodownNotFoundError):
            inv_repo.execute_inward_receipt_transaction(
                receipt=Receipt(
                    receiptId="RCP-MISSING",
                    godownId="GDN-MISSING",
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=100,
                    supplierId="SUP-1",
                    vehicleNumber="PB-10",
                    receivedAt=now,
                    status="RECEIVED",
                ),
                movement=StockMovement(
                    movementId="MOV-MISSING",
                    godownId="GDN-MISSING",
                    type="RECEIPT",
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=100,
                    referenceId="RCP-MISSING",
                    timestamp=now,
                ),
            )

    def test_filtered_movements_respect_limit(self, mocked_aws):
        inv_repo = InventoryRepository()
        # Seed 2 older RECEIPT movements and 2 newer DISPATCH movements
        for idx, (ts, mtype) in enumerate(
            [
                ("2026-09-02T10:00:00Z", "RECEIPT"),
                ("2026-09-02T10:01:00Z", "RECEIPT"),
                ("2026-09-02T10:02:00Z", "DISPATCH"),
                ("2026-09-02T10:03:00Z", "DISPATCH"),
            ],
            start=1,
        ):
            mocked_aws["table"].put_item(
                Item={
                    "PK": "GODOWN#GDN-1",
                    "SK": f"MOVEMENT#{ts}#MOV-{idx}",
                    "movementId": f"MOV-{idx}",
                    "godownId": "GDN-1",
                    "type": mtype,
                    "commodity": "WHEAT",
                    "variety": "SHARBATI",
                    "sku": "WHEAT-SHARBATI",
                    "quantityKg": 1000,
                    "referenceId": f"REF-{idx}",
                    "timestamp": ts,
                }
            )

        receipts = inv_repo.list_movements_by_godown("GDN-1", limit=2, movement_type="RECEIPT")
        assert len(receipts) == 2
        assert all(m.type == "RECEIPT" for m in receipts)

    def test_inward_receipt_decimal_weights_exact_stored_values(self, mocked_aws):
        godown_repo = GodownRepository()
        inv_repo = InventoryRepository()
        now = "2026-09-02T10:00:00Z"
        godown_repo.create_godown(
            Godown(
                godownId="GDN-DEC",
                name="Decimal Godown",
                location="Punjab",
                capacityKg=Decimal("1000"),
                currentStockKg=Decimal("0"),
                availableCapacityKg=Decimal("1000"),
                createdAt=now,
                updatedAt=now,
            )
        )

        gross = Decimal("100.35")
        tare = Decimal("20.15")
        net = gross - tare  # Decimal("80.20")

        inv_repo.execute_inward_receipt_transaction(
            receipt=Receipt(
                receiptId="RCP-DEC-1",
                godownId="GDN-DEC",
                commodity="WHEAT",
                variety="SHARBATI",
                grossWeightKg=gross,
                tareWeightKg=tare,
                netWeightKg=net,
                quantityKg=net,
                supplierId="SUP-1",
                vehicleNumber="PB-10-AZ-1234",
                receivedAt=now,
                status="RECEIVED",
            ),
            movement=StockMovement(
                movementId="MOV-DEC-1",
                godownId="GDN-DEC",
                type="RECEIPT",
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=net,
                referenceId="RCP-DEC-1",
                timestamp=now,
            ),
        )

        table = mocked_aws["table"]
        raw_receipt = table.get_item(Key={"PK": "RECEIPT#RCP-DEC-1", "SK": "METADATA"})["Item"]
        assert raw_receipt["grossWeightKg"] == Decimal("100.35")
        assert raw_receipt["tareWeightKg"] == Decimal("20.15")
        assert raw_receipt["netWeightKg"] == Decimal("80.2")
        assert raw_receipt["quantityKg"] == Decimal("80.2")
        assert isinstance(raw_receipt["netWeightKg"], Decimal)

        raw_movement = table.get_item(
            Key={"PK": "GODOWN#GDN-DEC", "SK": f"MOVEMENT#{now}#MOV-DEC-1"}
        )["Item"]
        assert raw_movement["quantityKg"] == Decimal("80.2")
        assert isinstance(raw_movement["quantityKg"], Decimal)

        raw_inventory = table.get_item(
            Key={"PK": "GODOWN#GDN-DEC", "SK": "INVENTORY#WHEAT#SHARBATI"}
        )["Item"]
        assert raw_inventory["quantityKg"] == Decimal("80.2")
        assert isinstance(raw_inventory["quantityKg"], Decimal)

        raw_godown = table.get_item(Key={"PK": "GODOWN#GDN-DEC", "SK": "METADATA"})["Item"]
        assert raw_godown["currentStockKg"] == Decimal("80.2")
        assert raw_godown["availableCapacityKg"] == Decimal("919.8")
        assert isinstance(raw_godown["currentStockKg"], Decimal)
        assert isinstance(raw_godown["availableCapacityKg"], Decimal)


class TestDispatchRepository:
    def test_throw_dispatch_not_found_when_updating_non_existent(self, mocked_aws):
        repo = DispatchRepository()
        with pytest.raises(DispatchNotFoundError):
            repo.update_dispatch_status("DSP-NON-EXISTENT", "PROCESSED")

    def test_update_dispatch_status_and_gsi1sk(self, mocked_aws):
        mocked_aws["table"].put_item(
            Item={
                "PK": "DISPATCH#DSP-1",
                "SK": "METADATA",
                "GSI1PK": "GODOWN#GDN-1",
                "GSI1SK": "STATUS#PENDING#DATE#2026-09-02T10:00:00Z",
                "dispatchId": "DSP-1",
                "godownId": "GDN-1",
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "quantityKg": 10000,
                "buyerId": "BUY-1",
                "vehicleNumber": "HR-26",
                "status": "PENDING",
                "createdAt": "2026-09-02T10:00:00Z",
            }
        )

        repo = DispatchRepository()
        updated = repo.update_dispatch_status("DSP-1", "PROCESSED", "2026-09-02T10:05:00Z")
        assert updated.status == "PROCESSED"
        assert updated.processedAt == "2026-09-02T10:05:00Z"

        # Verify GSI1SK updated in DynamoDB
        raw = mocked_aws["table"].get_item(
            Key={"PK": "DISPATCH#DSP-1", "SK": "METADATA"}
        )["Item"]
        assert raw["GSI1SK"] == "STATUS#PROCESSED#DATE#2026-09-02T10:00:00Z"

    def test_conditional_status_update_rejects_concurrent_duplicate(self, mocked_aws):
        mocked_aws["table"].put_item(
            Item={
                "PK": "DISPATCH#DSP-CONC-1",
                "SK": "METADATA",
                "GSI1PK": "GODOWN#GDN-1",
                "GSI1SK": "STATUS#PROCESSED#DATE#2026-09-02T10:00:00Z",
                "dispatchId": "DSP-CONC-1",
                "godownId": "GDN-1",
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "quantityKg": 10000,
                "buyerId": "BUY-1",
                "vehicleNumber": "HR-26",
                "status": "PROCESSED",
                "createdAt": "2026-09-02T10:00:00Z",
            }
        )

        repo = DispatchRepository()
        with pytest.raises(ConcurrencyConflictError):
            repo.update_dispatch_status(
                "DSP-CONC-1",
                "PROCESSED",
                "2026-09-02T10:05:00Z",
                expected_status="PENDING",
            )
