"""Pydantic validation schemas and payload validation helper."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Optional, TypeVar
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError as PydanticValidationError,
    field_validator,
    model_validator,
)
from domain.errors import ValidationError

T = TypeVar("T", bound=BaseModel)

TrimmedStr = Annotated[str, StringConstraints(strip_whitespace=True)]


def _normalize_decimal(d: Decimal) -> Decimal:
    if d == d.to_integral_value():
        return Decimal(int(d))
    return d.normalize()


def _parse_decimal_number(value: object) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("Must be a valid number, not boolean")
    if not isinstance(value, (int, float, Decimal)):
        raise ValueError("Must be a valid number")
    d = value if isinstance(value, Decimal) else (Decimal(value) if isinstance(value, int) else Decimal(str(value)))
    if not d.is_finite():
        raise ValueError("Must be a finite number")
    return _normalize_decimal(d)


class CreateGodownSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=100)
    location: str = Field(..., min_length=2, max_length=200)
    capacityKg: Decimal = Field(..., gt=0, le=Decimal("1000000000"))

    @field_validator("capacityKg", mode="before")
    @classmethod
    def check_capacity_not_bool(cls, v: object) -> Decimal:
        return _parse_decimal_number(v)


class CreateReceiptSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    commodity: str = Field(..., min_length=1, max_length=50)
    variety: str = Field(..., min_length=1, max_length=50)
    grossWeightKg: Decimal = Field(..., gt=0, le=Decimal("100000000"))
    tareWeightKg: Decimal = Field(..., ge=0, le=Decimal("100000000"))
    supplierId: str = Field(..., min_length=1, max_length=100)
    vehicleNumber: str = Field(..., min_length=3, max_length=20)

    @model_validator(mode="before")
    @classmethod
    def reject_client_net_or_quantity(cls, data: object) -> object:
        if isinstance(data, dict) and ("netWeightKg" in data or "quantityKg" in data):
            raise ValueError("Client must not supply netWeightKg or quantityKg; server calculates netWeightKg")
        return data

    @field_validator("grossWeightKg", "tareWeightKg", mode="before")
    @classmethod
    def validate_weight_decimal(cls, v: object) -> Decimal:
        return _parse_decimal_number(v)

    @field_validator("vehicleNumber", mode="after")
    @classmethod
    def normalize_vehicle_number(cls, v: str) -> str:
        return v.upper()

    @model_validator(mode="after")
    def validate_tare_less_than_gross(self) -> "CreateReceiptSchema":
        if self.tareWeightKg >= self.grossWeightKg:
            raise ValueError("tareWeightKg must be strictly less than grossWeightKg")
        return self

    @property
    def netWeightKg(self) -> Decimal:
        return _normalize_decimal(self.grossWeightKg - self.tareWeightKg)


class CreateDispatchSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    commodity: str = Field(..., min_length=1, max_length=50)
    variety: str = Field(..., min_length=1, max_length=50)
    quantityKg: Decimal = Field(..., gt=0, le=Decimal("100000000"))
    buyerId: str = Field(..., min_length=1, max_length=100)
    vehicleNumber: str = Field(..., min_length=1, max_length=50)

    @field_validator("quantityKg", mode="before")
    @classmethod
    def check_qty_not_bool(cls, v: object) -> Decimal:
        return _parse_decimal_number(v)


class DispatchJobMessageSchema(BaseModel):
    dispatchId: str = Field(..., min_length=1)
    godownId: str = Field(..., min_length=1)
    commodity: str = Field(..., min_length=1)
    variety: str = Field(..., min_length=1)
    quantityKg: Decimal = Field(..., gt=0)
    buyerId: str = Field(..., min_length=1)
    vehicleNumber: str = Field(..., min_length=1)
    timestamp: str

    @field_validator("quantityKg", mode="before")
    @classmethod
    def check_job_qty_not_bool(cls, v: object) -> Decimal:
        return _parse_decimal_number(v)

    @field_validator("timestamp")
    @classmethod
    def validate_iso_datetime(cls, v: str) -> str:
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Invalid ISO 8601 datetime format") from exc
        return v


class QueryMovementsSchema(BaseModel):
    limit: int = Field(default=50, ge=1, le=100)
    startTime: Optional[str] = None
    endTime: Optional[str] = None
    type: Optional[Literal["RECEIPT", "GOODS_RECEIPT", "DISPATCH"]] = None

    @field_validator("startTime", "endTime")
    @classmethod
    def validate_optional_datetime(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Invalid ISO 8601 datetime format") from exc
        return v


class QueryInventorySchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    commodity: Optional[str] = None
    variety: Optional[str] = None
    sku: Optional[str] = None


class QueryDispatchesSchema(BaseModel):
    status: Optional[Literal["PENDING", "PROCESSED", "FAILED"]] = None
    limit: int = Field(default=50, ge=1, le=100)


def validate_payload(schema_cls: type[T], data: object) -> T:
    """Validate data against a Pydantic schema and raise domain ValidationError on failure."""
    if not isinstance(data, dict):
        raise ValidationError("Validation failed: payload must be a JSON object")
    try:
        return schema_cls.model_validate(data)
    except PydanticValidationError as exc:
        error_messages = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'payload'}: {err['msg']}"
            for err in exc.errors()
        )
        raise ValidationError(f"Validation failed: {error_messages}", exc.errors()) from exc
