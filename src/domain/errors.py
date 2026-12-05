"""Domain-specific custom errors for GrainOS."""

from decimal import Decimal
from typing import Any, Optional


class DomainError(Exception):
    status_code: int = 500
    error_code: str = "DOMAIN_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class GodownNotFoundError(DomainError):
    status_code = 404
    error_code = "GODOWN_NOT_FOUND"

    def __init__(self, godown_id: str) -> None:
        super().__init__(f"Godown with ID '{godown_id}' was not found.")


class ReceiptNotFoundError(DomainError):
    status_code = 404
    error_code = "RECEIPT_NOT_FOUND"

    def __init__(self, receipt_id: str) -> None:
        super().__init__(f"Receipt with ID '{receipt_id}' was not found.")


class DispatchNotFoundError(DomainError):
    status_code = 404
    error_code = "DISPATCH_NOT_FOUND"

    def __init__(self, dispatch_id: str) -> None:
        super().__init__(f"Dispatch with ID '{dispatch_id}' was not found.")


class InventoryItemNotFoundError(DomainError):
    status_code = 404
    error_code = "INVENTORY_ITEM_NOT_FOUND"

    def __init__(self, godown_id: str, commodity: str, variety: Optional[str] = None) -> None:
        if variety:
            msg = f"Inventory item for commodity '{commodity}' ({variety}) was not found in godown '{godown_id}'."
        else:
            msg = f"Inventory item for commodity '{commodity}' was not found in godown '{godown_id}'."
        super().__init__(msg)


class CapacityExceededError(DomainError):
    status_code = 422
    error_code = "CAPACITY_EXCEEDED"

    def __init__(
        self,
        godown_id: str,
        requested_kg: int | float | Decimal,
        available_kg: int | float | Decimal,
    ) -> None:
        self.godown_id = godown_id
        self.requested_kg = requested_kg
        self.available_kg = available_kg
        super().__init__(
            f"Inward receipt of {requested_kg} kg exceeds available capacity of {available_kg} kg for godown '{godown_id}'."
        )


class InsufficientStockError(DomainError):
    status_code = 422
    error_code = "INSUFFICIENT_STOCK"

    def __init__(
        self,
        godown_id: str,
        commodity: str,
        variety: str,
        requested_kg: int | float | Decimal,
        available_kg: int | float | Decimal,
    ) -> None:
        self.godown_id = godown_id
        self.commodity = commodity
        self.variety = variety
        self.requested_kg = requested_kg
        self.available_kg = available_kg
        super().__init__(
            f"Insufficient stock in godown '{godown_id}' for {commodity} ({variety}). "
            f"Requested: {requested_kg} kg, Available: {available_kg} kg."
        )


class IdempotencyConflictError(DomainError):
    status_code = 409
    error_code = "IDEMPOTENCY_CONFLICT"

    def __init__(self, idempotency_key: str) -> None:
        super().__init__(
            f"An operation with Idempotency-Key '{idempotency_key}' is currently in-flight or conflicting."
        )


class ValidationError(DomainError):
    status_code = 400
    error_code = "VALIDATION_ERROR"

    def __init__(self, message: str, details: Optional[Any] = None) -> None:
        super().__init__(message)
        self.details = details


class InvalidStateError(DomainError):
    status_code = 400
    error_code = "INVALID_STATE"

    def __init__(self, message: str) -> None:
        super().__init__(message)


class ConcurrencyConflictError(DomainError):
    status_code = 409
    error_code = "CONCURRENCY_CONFLICT"

    def __init__(
        self,
        message: str = "A concurrent modification conflict occurred. Please retry.",
    ) -> None:
        super().__init__(message)
