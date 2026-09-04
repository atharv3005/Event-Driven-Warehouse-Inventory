/**
 * Domain Models for GrainOS Warehouse Inventory System
 */

export type MovementType = 'RECEIPT' | 'GOODS_RECEIPT' | 'DISPATCH';
export type DispatchStatus = 'PENDING' | 'PROCESSED' | 'FAILED';
export type ReceiptStatus = 'RECEIVED' | 'CANCELLED';

export interface Godown {
  godownId: string;
  name: string;
  location: string;
  capacityKg: number;
  currentStockKg: number;
  availableCapacityKg: number;
  createdAt: string;
  updatedAt: string;
}

export interface InventoryItem {
  godownId: string;
  commodity: string;
  variety: string;
  sku?: string;
  quantityKg: number;
  reservedQuantityKg: number;
  updatedAt: string;
}

export interface StockMovement {
  movementId: string;
  godownId: string;
  type: MovementType;
  commodity: string;
  variety: string;
  sku?: string;
  quantityKg: number;
  resultingStockKg?: number;
  referenceId: string;
  timestamp: string;
}

export interface Receipt {
  receiptId: string;
  godownId: string;
  commodity: string;
  variety: string;
  sku?: string;
  quantityKg: number;
  supplierId: string;
  vehicleNumber: string;
  receivedAt: string;
  status: ReceiptStatus;
}

export interface Dispatch {
  dispatchId: string;
  godownId: string;
  commodity: string;
  variety: string;
  sku?: string;
  quantityKg: number;
  buyerId: string;
  vehicleNumber: string;
  status: DispatchStatus;
  createdAt: string;
  processedAt?: string;
  failureReason?: string;
}

export interface IdempotencyRecord {
  idempotencyKey: string;
  responseCode: number;
  responseBody: string;
  createdAt: string;
  ttl: number;
}

export interface DispatchJobMessage {
  dispatchId: string;
  godownId: string;
  commodity: string;
  variety: string;
  quantityKg: number;
  buyerId: string;
  vehicleNumber: string;
  timestamp: string;
}

export interface CommodityBreakdown {
  commodity: string;
  variety: string;
  quantityKg: number;
  reservedQuantityKg: number;
}

export interface CapacityOverview {
  godownId: string;
  name: string;
  capacityKg: number;
  currentStockKg: number;
  availableCapacityKg: number;
  utilizationPercentage: number;
  commoditiesBreakdown: CommodityBreakdown[];
}

/**
 * DynamoDB Single-Table Representation
 */
export interface DynamoDbItem {
  PK: string;
  SK: string;
  GSI1PK?: string;
  GSI1SK?: string;
  ttl?: number;
  [key: string]: unknown;
}
