"""Inventory business logic service."""

from datetime import datetime, timezone
from decimal import Decimal
import json
import time
from typing import Optional
import uuid

from domain.errors import (
    CapacityExceededError,
    GodownNotFoundError,
    InventoryItemNotFoundError,
    ReceiptNotFoundError,
)
from domain.models import (
    CapacityOverview,
    CommodityBreakdown,
    Godown,
    IdempotencyRecord,
    InventoryItem,
    Receipt,
    StockMovement,
    format_sku,
)
from repositories.godown_repository import GodownRepository, godown_repository
from repositories.idempotency_repository import IdempotencyRepository, idempotency_repository
from repositories.inventory_repository import InventoryRepository, inventory_repository
from utils.logger import logger
from utils.metrics import MetricUnit, metrics
from utils.response import serialize_json
from validation.schemas import CreateGodownSchema, CreateReceiptSchema, QueryMovementsSchema


class InventoryService:
    def __init__(
        self,
        godown_repo: GodownRepository = godown_repository,
        inventory_repo: InventoryRepository = inventory_repository,
        idempotency_repo: IdempotencyRepository = idempotency_repository,
    ) -> None:
        self.godown_repo = godown_repo
        self.inventory_repo = inventory_repo
        self.idempotency_repo = idempotency_repo

    def create_godown(self, input_data: CreateGodownSchema) -> Godown:
        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        godown_id = f"GDN-{uuid.uuid4().hex[:8].upper()}"

        godown = Godown(
            godownId=godown_id,
            name=input_data.name,
            location=input_data.location,
            capacityKg=input_data.capacityKg,
            currentStockKg=0,
            availableCapacityKg=input_data.capacityKg,
            createdAt=now,
            updatedAt=now,
        )

        saved = self.godown_repo.create_godown(godown)
        metrics.add_metric(name="GodownsCreated", unit=MetricUnit.Count, value=1)
        return saved

    def get_godown(self, godown_id: str) -> Godown:
        godown = self.godown_repo.get_godown_by_id(godown_id)
        if not godown:
            raise GodownNotFoundError(godown_id)
        return godown

    def get_capacity_overview(self, godown_id: str) -> CapacityOverview:
        godown = self.get_godown(godown_id)
        inventories = self.inventory_repo.list_inventory_by_godown(godown_id)

        breakdown = [
            CommodityBreakdown(
                commodity=item.commodity,
                variety=item.variety,
                quantityKg=item.quantityKg,
                reservedQuantityKg=item.reservedQuantityKg or 0,
            )
            for item in inventories
        ]

        utilization = (
            float(round((Decimal(str(godown.currentStockKg)) / Decimal(str(godown.capacityKg))) * 100, 2))
            if godown.capacityKg > 0
            else 0.0
        )

        return CapacityOverview(
            godownId=godown.godownId,
            name=godown.name,
            capacityKg=godown.capacityKg,
            currentStockKg=godown.currentStockKg,
            availableCapacityKg=godown.availableCapacityKg,
            utilizationPercentage=utilization,
            commoditiesBreakdown=breakdown,
        )

    def get_inventory(self, godown_id: str) -> list[InventoryItem]:
        self.get_godown(godown_id)
        return self.inventory_repo.list_inventory_by_godown(godown_id)

    def get_inventory_by_sku(
        self, godown_id: str, commodity: str, variety: str
    ) -> InventoryItem:
        self.get_godown(godown_id)
        item = self.inventory_repo.get_inventory_item(godown_id, commodity, variety)
        if not item:
            raise InventoryItemNotFoundError(godown_id, commodity, variety)
        return item

    def get_movements(
        self, godown_id: str, query: QueryMovementsSchema
    ) -> list[StockMovement]:
        self.get_godown(godown_id)
        return self.inventory_repo.list_movements_by_godown(
            godown_id=godown_id,
            limit=query.limit,
            start_time=query.startTime,
            end_time=query.endTime,
            movement_type=query.type,
        )

    def get_receipt(
        self, receipt_id: str, godown_id: Optional[str] = None
    ) -> Receipt:
        receipt = self.inventory_repo.get_receipt_by_id(receipt_id)
        if not receipt:
            raise ReceiptNotFoundError(receipt_id)
        if godown_id and receipt.godownId != godown_id:
            raise ReceiptNotFoundError(receipt_id)
        return receipt

    def create_receipt(
        self,
        godown_id: str,
        input_data: CreateReceiptSchema,
        idempotency_key: Optional[str] = None,
    ) -> tuple[Receipt, bool]:
        if idempotency_key:
            cached = self.idempotency_repo.get_idempotency_record(idempotency_key)
            if cached:
                logger.info("Idempotency hit for inward receipt", extra={"idempotencyKey": idempotency_key})
                return Receipt(**json.loads(cached.responseBody, parse_float=Decimal)), True

        net_weight = input_data.netWeightKg
        godown = self.get_godown(godown_id)
        if godown.availableCapacityKg < net_weight:
            raise CapacityExceededError(
                godown_id, net_weight, godown.availableCapacityKg
            )

        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        receipt_id = f"RCP-{uuid.uuid4().hex[:8].upper()}"
        movement_id = f"MOV-{uuid.uuid4().hex[:8].upper()}"
        sku = format_sku(input_data.commodity, input_data.variety)

        receipt = Receipt(
            receiptId=receipt_id,
            godownId=godown_id,
            commodity=input_data.commodity,
            variety=input_data.variety,
            sku=sku,
            grossWeightKg=input_data.grossWeightKg,
            tareWeightKg=input_data.tareWeightKg,
            netWeightKg=net_weight,
            quantityKg=net_weight,
            supplierId=input_data.supplierId,
            vehicleNumber=input_data.vehicleNumber,
            receivedAt=now,
            status="RECEIVED",
        )

        movement = StockMovement(
            movementId=movement_id,
            godownId=godown_id,
            type="RECEIPT",
            commodity=input_data.commodity,
            variety=input_data.variety,
            sku=sku,
            quantityKg=net_weight,
            referenceId=receipt_id,
            timestamp=now,
        )

        idempotency_record: Optional[IdempotencyRecord] = None
        if idempotency_key:
            ttl = int(time.time()) + 86400
            idempotency_record = IdempotencyRecord(
                idempotencyKey=idempotency_key,
                responseCode=201,
                responseBody=serialize_json(receipt.model_dump(exclude_none=True)),
                createdAt=now,
                ttl=ttl,
            )

        self.inventory_repo.execute_inward_receipt_transaction(
            receipt=receipt,
            movement=movement,
            idempotency_record=idempotency_record,
        )

        metrics.add_metric(name="GrainReceivedKg", unit=MetricUnit.Count, value=net_weight)
        metrics.add_metric(name="ReceiptsCount", unit=MetricUnit.Count, value=1)

        return receipt, False


inventory_service = InventoryService()
