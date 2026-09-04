/**
 * Domain-specific custom errors for GrainOS
 */

export abstract class DomainError extends Error {
  abstract readonly statusCode: number;
  abstract readonly errorCode: string;

  constructor(message: string) {
    super(message);
    this.name = this.constructor.name;
    Error.captureStackTrace(this, this.constructor);
  }
}

export class GodownNotFoundError extends DomainError {
  readonly statusCode = 404;
  readonly errorCode = 'GODOWN_NOT_FOUND';

  constructor(godownId: string) {
    super(`Godown with ID '${godownId}' was not found.`);
  }
}

export class ReceiptNotFoundError extends DomainError {
  readonly statusCode = 404;
  readonly errorCode = 'RECEIPT_NOT_FOUND';

  constructor(receiptId: string) {
    super(`Receipt with ID '${receiptId}' was not found.`);
  }
}

export class DispatchNotFoundError extends DomainError {
  readonly statusCode = 404;
  readonly errorCode = 'DISPATCH_NOT_FOUND';

  constructor(dispatchId: string) {
    super(`Dispatch with ID '${dispatchId}' was not found.`);
  }
}

export class InventoryItemNotFoundError extends DomainError {
  readonly statusCode = 404;
  readonly errorCode = 'INVENTORY_ITEM_NOT_FOUND';

  constructor(godownId: string, commodity: string, variety?: string) {
    super(
      variety
        ? `Inventory item for commodity '${commodity}' (${variety}) was not found in godown '${godownId}'.`
        : `Inventory item for commodity '${commodity}' was not found in godown '${godownId}'.`
    );
  }
}

export class CapacityExceededError extends DomainError {
  readonly statusCode = 422;
  readonly errorCode = 'CAPACITY_EXCEEDED';

  constructor(
    readonly godownId: string,
    readonly requestedKg: number,
    readonly availableKg: number
  ) {
    super(
      `Inward receipt of ${requestedKg} kg exceeds available capacity of ${availableKg} kg for godown '${godownId}'.`
    );
  }
}

export class InsufficientStockError extends DomainError {
  readonly statusCode = 422;
  readonly errorCode = 'INSUFFICIENT_STOCK';

  constructor(
    readonly godownId: string,
    readonly commodity: string,
    readonly variety: string,
    readonly requestedKg: number,
    readonly availableKg: number
  ) {
    super(
      `Insufficient stock in godown '${godownId}' for ${commodity} (${variety}). Requested: ${requestedKg} kg, Available: ${availableKg} kg.`
    );
  }
}

export class IdempotencyConflictError extends DomainError {
  readonly statusCode = 409;
  readonly errorCode = 'IDEMPOTENCY_CONFLICT';

  constructor(idempotencyKey: string) {
    super(`An operation with Idempotency-Key '${idempotencyKey}' is currently in-flight or conflicting.`);
  }
}

export class ValidationError extends DomainError {
  readonly statusCode = 400;
  readonly errorCode = 'VALIDATION_ERROR';

  constructor(message: string, readonly details?: unknown) {
    super(message);
  }
}

export class InvalidStateError extends DomainError {
  readonly statusCode = 400;
  readonly errorCode = 'INVALID_STATE';

  constructor(message: string) {
    super(message);
  }
}

export class ConcurrencyConflictError extends DomainError {
  readonly statusCode = 409;
  readonly errorCode = 'CONCURRENCY_CONFLICT';

  constructor(message: string = 'A concurrent modification conflict occurred. Please retry.') {
    super(message);
  }
}
