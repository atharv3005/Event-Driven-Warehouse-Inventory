"""Pydantic validation schemas and payload validation helper."""

from datetime import datetime
from typing import Annotated, Literal, Optional, TypeVar
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError as PydanticValidationError, field_validator
from domain.errors import ValidationError

T = TypeVar("T", bound=BaseModel)

TrimmedStr = Annotated[str, StringConstraints(strip_whitespace=True)]


def _reject_bool_number(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Must be a valid number, not boolean")
    return value


class CreateGodownSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=100)
    location: str = Field(..., min_length=2, max_length=200)
    capacityKg: int | float = Field(..., gt=0, le=1_000_000_000)

    @field_validator("capacityKg", mode="before")
    @classmethod
    def check_capacity_not_bool(cls, v: object) -> object:
        return _reject_bool_number(v)


class CreateReceiptSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    commodity: str = Field(..., min_length=1, max_length=50)
    variety: str = Field(..., min_length=1, max_length=50)
    quantityKg: int | float = Field(..., gt=0, le=100_000_000)
    supplierId: str = Field(..., min_length=1, max_length=100)
    vehicleNumber: str = Field(..., min_length=1, max_length=50)

    @field_validator("quantityKg", mode="before")
    @classmethod
    def check_qty_not_bool(cls, v: object) -> object:
        return _reject_bool_number(v)


class CreateDispatchSchema(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    commodity: str = Field(..., min_length=1, max_length=50)
    variety: str = Field(..., min_length=1, max_length=50)
    quantityKg: int | float = Field(..., gt=0, le=100_000_000)
    buyerId: str = Field(..., min_length=1, max_length=100)
    vehicleNumber: str = Field(..., min_length=1, max_length=50)

    @field_validator("quantityKg", mode="before")
    @classmethod
    def check_qty_not_bool(cls, v: object) -> object:
        return _reject_bool_number(v)


class DispatchJobMessageSchema(BaseModel):
    dispatchId: str = Field(..., min_length=1)
    godownId: str = Field(..., min_length=1)
    commodity: str = Field(..., min_length=1)
    variety: str = Field(..., min_length=1)
    quantityKg: int | float = Field(..., gt=0)
    buyerId: str = Field(..., min_length=1)
    vehicleNumber: str = Field(..., min_length=1)
    timestamp: str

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
