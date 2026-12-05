"""Domain models for GrainOS Warehouse Inventory System."""

from decimal import Decimal
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict

MovementType = Literal["RECEIPT", "GOODS_RECEIPT", "DISPATCH"]
DispatchStatus = Literal["PENDING", "PROCESSED", "FAILED"]
ReceiptStatus = Literal["RECEIVED", "CANCELLED"]

Number = Decimal | int


def format_sku(commodity: str, variety: str) -> str:
    return f"{commodity.strip().upper()}-{variety.strip().upper()}"


class Godown(BaseModel):
    model_config = ConfigDict(extra="ignore")

    godownId: str
    name: str
    location: str
    capacityKg: Number
    currentStockKg: Number
    availableCapacityKg: Number
    createdAt: str
    updatedAt: str


class InventoryItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    godownId: str
    commodity: str
    variety: str
    sku: Optional[str] = None
    quantityKg: Number
    reservedQuantityKg: Number = 0
    updatedAt: str


class StockMovement(BaseModel):
    model_config = ConfigDict(extra="ignore")

    movementId: str
    godownId: str
    type: MovementType
    commodity: str
    variety: str
    sku: Optional[str] = None
    quantityKg: Number
    resultingStockKg: Optional[Number] = None
    referenceId: str
    timestamp: str


class Receipt(BaseModel):
    model_config = ConfigDict(extra="ignore")

    receiptId: str
    godownId: str
    commodity: str
    variety: str
    sku: Optional[str] = None
    grossWeightKg: Optional[Number] = None
    tareWeightKg: Optional[Number] = None
    netWeightKg: Optional[Number] = None
    quantityKg: Number
    supplierId: str
    vehicleNumber: str
    receivedAt: str
    status: ReceiptStatus


class Dispatch(BaseModel):
    model_config = ConfigDict(extra="ignore")

    dispatchId: str
    godownId: str
    commodity: str
    variety: str
    sku: Optional[str] = None
    quantityKg: Number
    buyerId: str
    vehicleNumber: str
    status: DispatchStatus
    createdAt: str
    processedAt: Optional[str] = None
    failureReason: Optional[str] = None


class IdempotencyRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    idempotencyKey: str
    responseCode: int
    responseBody: str
    createdAt: str
    ttl: int


class DispatchJobMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    dispatchId: str
    godownId: str
    commodity: str
    variety: str
    quantityKg: Number
    buyerId: str
    vehicleNumber: str
    timestamp: str


class CommodityBreakdown(BaseModel):
    model_config = ConfigDict(extra="ignore")

    commodity: str
    variety: str
    quantityKg: Number
    reservedQuantityKg: Number = 0


class CapacityOverview(BaseModel):
    model_config = ConfigDict(extra="ignore")

    godownId: str
    name: str
    capacityKg: Number
    currentStockKg: Number
    availableCapacityKg: Number
    utilizationPercentage: float
    commoditiesBreakdown: list[CommodityBreakdown]


DynamoDbItem = dict[str, Any]
