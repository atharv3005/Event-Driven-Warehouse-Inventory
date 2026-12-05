"""Unit tests for InventoryService and DispatchService using moto (mirrors inventoryService.test.ts)."""

import json
import pytest
from domain.errors import (
    CapacityExceededError,
    GodownNotFoundError,
    InsufficientStockError,
)
from services.dispatch_service import DispatchService
from services.inventory_service import InventoryService
from validation.schemas import CreateDispatchSchema, CreateGodownSchema, CreateReceiptSchema


class TestGodownManagement:
    def test_create_new_godown(self, mocked_aws):
        service = InventoryService()
        result = service.create_godown(
            CreateGodownSchema(
                name="Warehouse North",
                location="Punjab, India",
                capacityKg=100000,
            )
        )
        assert result.name == "Warehouse North"
        assert result.capacityKg == 100000
        assert result.availableCapacityKg == 100000
        assert result.currentStockKg == 0
        assert result.godownId.startswith("GDN-")

    def test_retrieve_existing_godown_by_id(self, mocked_aws):
        service = InventoryService()
        created = service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=200000,
            )
        )
        fetched = service.get_godown(created.godownId)
        assert fetched.godownId == created.godownId
        assert fetched.capacityKg == 200000

    def test_throw_godown_not_found_when_missing(self, mocked_aws):
        service = InventoryService()
        with pytest.raises(GodownNotFoundError):
            service.get_godown("GDN-NON-EXISTENT")


class TestInwardGrainReceiptFlow:
    def test_reject_receipt_when_exceeding_available_capacity(self, mocked_aws):
        service = InventoryService()
        godown = service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=100000,
            )
        )
        service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=90000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
        )

        with pytest.raises(CapacityExceededError):
            service.create_receipt(
                godown.godownId,
                CreateReceiptSchema(
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=25000,
                    supplierId="SUP-01",
                    vehicleNumber="PB-10-1234",
                ),
            )

    def test_execute_atomic_transaction_for_valid_inward_receipt(self, mocked_aws):
        service = InventoryService()
        godown = service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=100000,
            )
        )
        receipt, replayed = service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=15000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
        )
        assert replayed is False
        assert receipt.receiptId.startswith("RCP-")
        assert receipt.quantityKg == 15000
        assert receipt.status == "RECEIVED"

        updated_godown = service.get_godown(godown.godownId)
        assert updated_godown.currentStockKg == 15000
        assert updated_godown.availableCapacityKg == 85000

    def test_return_cached_response_when_idempotency_key_replayed(self, mocked_aws):
        service = InventoryService()
        godown = service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=100000,
            )
        )
        first_receipt, first_replay = service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=15000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
            idempotency_key="my-idempotency-key-1",
        )
        second_receipt, second_replay = service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=15000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
            idempotency_key="my-idempotency-key-1",
        )
        assert first_replay is False
        assert second_replay is True
        assert second_receipt.receiptId == first_receipt.receiptId
        assert service.get_godown(godown.godownId).currentStockKg == 15000


class TestOutwardDispatchFlow:
    def test_reject_dispatch_when_available_stock_insufficient(self, mocked_aws):
        inv_service = InventoryService()
        dsp_service = DispatchService()
        godown = inv_service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=100000,
            )
        )
        inv_service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=5000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
        )

        with pytest.raises(InsufficientStockError):
            dsp_service.create_dispatch(
                godown.godownId,
                CreateDispatchSchema(
                    commodity="WHEAT",
                    variety="SHARBATI",
                    quantityKg=10000,
                    buyerId="BUYER-01",
                    vehicleNumber="HR-26-9999",
                ),
            )

    def test_atomically_create_pending_dispatch_for_stream_outbox(self, mocked_aws):
        inv_service = InventoryService()
        dsp_service = DispatchService()
        godown = inv_service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=100000,
            )
        )
        inv_service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="wheat",
                variety="sharbati",
                quantityKg=30000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
        )

        dispatch, replayed = dsp_service.create_dispatch(
            godown.godownId,
            CreateDispatchSchema(
                commodity="wheat",
                variety="sharbati",
                quantityKg=10000,
                buyerId="BUYER-01",
                vehicleNumber="HR-26-9999",
            ),
        )
        assert replayed is False
        assert dispatch.dispatchId.startswith("DSP-")
        assert dispatch.status == "PENDING"
        assert dispatch.sku == "WHEAT-SHARBATI"

        # Verify DynamoDB item persisted in PENDING state for stream outbox
        stored = mocked_aws["table"].get_item(
            Key={"PK": f"DISPATCH#{dispatch.dispatchId}", "SK": "METADATA"}
        )["Item"]
        assert stored["status"] == "PENDING"
        assert stored["sku"] == "WHEAT-SHARBATI"


class TestCapacityOverview:
    def test_calculate_capacity_utilization_and_breakdown(self, mocked_aws):
        service = InventoryService()
        godown = service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=100000,
            )
        )
        service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=50000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
        )
        service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="RICE",
                variety="BASMATI",
                quantityKg=25000,
                supplierId="SUP-02",
                vehicleNumber="PB-10-5678",
            ),
        )

        overview = service.get_capacity_overview(godown.godownId)
        assert overview.capacityKg == 100000
        assert overview.currentStockKg == 75000
        assert overview.availableCapacityKg == 25000
        assert overview.utilizationPercentage == 75.0
        assert len(overview.commoditiesBreakdown) == 2

    def test_retrieve_inventory_for_specific_sku(self, mocked_aws):
        service = InventoryService()
        godown = service.create_godown(
            CreateGodownSchema(
                name="Warehouse South",
                location="Tamil Nadu",
                capacityKg=100000,
            )
        )
        service.create_receipt(
            godown.godownId,
            CreateReceiptSchema(
                commodity="WHEAT",
                variety="SHARBATI",
                quantityKg=50000,
                supplierId="SUP-01",
                vehicleNumber="PB-10-1234",
            ),
        )

        item = service.get_inventory_by_sku(godown.godownId, "WHEAT", "SHARBATI")
        assert item.commodity == "WHEAT"
        assert item.variety == "SHARBATI"
        assert item.quantityKg == 50000
