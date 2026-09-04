import {
  GetCommand,
  QueryCommand,
  TransactWriteCommand,
  type TransactWriteCommandInput,
} from '@aws-sdk/lib-dynamodb';
import { TransactionCanceledException } from '@aws-sdk/client-dynamodb';
import type {
  Dispatch,
  IdempotencyRecord,
  InventoryItem,
  MovementType,
  Receipt,
  StockMovement,
} from '../domain/models.js';
import {
  CapacityExceededError,
  ConcurrencyConflictError,
  GodownNotFoundError,
  IdempotencyConflictError,
  InsufficientStockError,
} from '../domain/errors.js';
import { dynamoDbClient, TABLE_NAME } from '../utils/dynamoClient.js';
import { logger } from '../utils/logger.js';

export interface ExecuteInwardReceiptParams {
  receipt: Receipt;
  movement: StockMovement;
  idempotencyRecord?: IdempotencyRecord;
}

export interface ExecuteOutwardDispatchParams {
  dispatch: Dispatch;
  movement: StockMovement;
  idempotencyRecord?: IdempotencyRecord;
}

export class InventoryRepository {
  /**
   * Retrieves specific commodity variety inventory in a godown
   */
  async getInventoryItem(
    godownId: string,
    commodity: string,
    variety: string
  ): Promise<InventoryItem | null> {
    const result = await dynamoDbClient.send(
      new GetCommand({
        TableName: TABLE_NAME,
        Key: {
          PK: `GODOWN#${godownId}`,
          SK: `INVENTORY#${commodity.toUpperCase()}#${variety.toUpperCase()}`,
        },
      })
    );

    if (!result || !result.Item) {
      return null;
    }

    const { PK: _pk, SK: _sk, ...item } = result.Item;
    return item as InventoryItem;
  }

  /**
   * Lists all commodity inventories stored in a godown
   */
  async listInventoryByGodown(godownId: string): Promise<InventoryItem[]> {
    const result = await dynamoDbClient.send(
      new QueryCommand({
        TableName: TABLE_NAME,
        KeyConditionExpression: 'PK = :pk AND begins_with(SK, :skPrefix)',
        ExpressionAttributeValues: {
          ':pk': `GODOWN#${godownId}`,
          ':skPrefix': 'INVENTORY#',
        },
      })
    );

    if (!result || !result.Items) {
      return [];
    }

    return result.Items.map((item) => {
      const { PK: _pk, SK: _sk, ...inventory } = item;
      return inventory as InventoryItem;
    });
  }

  /**
   * Lists stock movements ledger for a godown with optional filtering
   */
  async listMovementsByGodown(
    godownId: string,
    limit: number = 50,
    startTime?: string,
    endTime?: string,
    type?: MovementType
  ): Promise<StockMovement[]> {
    let keyCondition = 'PK = :pk AND begins_with(SK, :skPrefix)';
    const expressionAttributeValues: Record<string, unknown> = {
      ':pk': `GODOWN#${godownId}`,
      ':skPrefix': 'MOVEMENT#',
    };

    if (startTime && endTime) {
      keyCondition = 'PK = :pk AND SK BETWEEN :startSK AND :endSK';
      expressionAttributeValues[':startSK'] = `MOVEMENT#${startTime}`;
      expressionAttributeValues[':endSK'] = `MOVEMENT#${endTime}#\uffff`;
      delete expressionAttributeValues[':skPrefix'];
    } else if (startTime) {
      keyCondition = 'PK = :pk AND SK >= :startSK';
      expressionAttributeValues[':startSK'] = `MOVEMENT#${startTime}`;
      delete expressionAttributeValues[':skPrefix'];
    }

    let filterExpression: string | undefined = undefined;
    const expressionAttributeNames: Record<string, string> = {};

    if (type) {
      if (type === 'RECEIPT' || type === 'GOODS_RECEIPT') {
        filterExpression = '(#type = :t1 OR #type = :t2)';
        expressionAttributeValues[':t1'] = 'RECEIPT';
        expressionAttributeValues[':t2'] = 'GOODS_RECEIPT';
        expressionAttributeNames['#type'] = 'type';
      } else {
        filterExpression = '#type = :movementType';
        expressionAttributeValues[':movementType'] = type;
        expressionAttributeNames['#type'] = 'type';
      }
    }

    const result = await dynamoDbClient.send(
      new QueryCommand({
        TableName: TABLE_NAME,
        KeyConditionExpression: keyCondition,
        FilterExpression: filterExpression,
        ExpressionAttributeNames: type ? { '#type': 'type' } : undefined,
        ExpressionAttributeValues: expressionAttributeValues,
        ScanIndexForward: false, // Descending order (newest movements first)
        Limit: limit,
      })
    );

    if (!result || !result.Items) {
      return [];
    }

    return result.Items.map((item) => {
      const { PK: _pk, SK: _sk, ...movement } = item;
      return movement as StockMovement;
    });
  }

  /**
   * Retrieves a receipt by ID
   */
  async getReceiptById(receiptId: string): Promise<Receipt | null> {
    const result = await dynamoDbClient.send(
      new GetCommand({
        TableName: TABLE_NAME,
        Key: {
          PK: `RECEIPT#${receiptId}`,
          SK: 'METADATA',
        },
      })
    );

    if (!result || !result.Item) {
      return null;
    }

    const { PK: _pk, SK: _sk, ...receipt } = result.Item;
    return receipt as Receipt;
  }

  /**
   * Atomically executes the Inward Grain Receipt Transaction:
   * 1. Update Godown: currentStockKg += qty, availableCapacityKg -= qty with condition availableCapacityKg >= qty
   * 2. Put Receipt record (RECEIPT#<receiptId> / METADATA)
   * 3. Put Movement ledger (GODOWN#<godownId> / MOVEMENT#<timestamp>#<movementId>)
   * 4. Upsert Commodity Inventory (GODOWN#<godownId> / INVENTORY#<commodity>#<variety>)
   * 5. Put Idempotency Record if key provided
   */
  async executeInwardReceiptTransaction(params: ExecuteInwardReceiptParams): Promise<void> {
    const { receipt, movement, idempotencyRecord } = params;
    const now = new Date().toISOString();
    const commodityUpper = receipt.commodity.toUpperCase();
    const varietyUpper = receipt.variety.toUpperCase();

    const transactItems: NonNullable<TransactWriteCommandInput['TransactItems']> = [
      // 1. Godown Capacity Update with strict availableCapacity check
      {
        Update: {
          TableName: TABLE_NAME,
          Key: {
            PK: `GODOWN#${receipt.godownId}`,
            SK: 'METADATA',
          },
          UpdateExpression:
            'SET currentStockKg = currentStockKg + :qty, availableCapacityKg = availableCapacityKg - :qty, updatedAt = :now',
          ConditionExpression: 'attribute_exists(PK) AND availableCapacityKg >= :qty',
          ExpressionAttributeValues: {
            ':qty': receipt.quantityKg,
            ':now': now,
          },
        },
      },
      // 2. Put Receipt Record
      {
        Put: {
          TableName: TABLE_NAME,
          Item: {
            PK: `RECEIPT#${receipt.receiptId}`,
            SK: 'METADATA',
            receiptId: receipt.receiptId,
            godownId: receipt.godownId,
            commodity: receipt.commodity,
            variety: receipt.variety,
            sku: receipt.sku || `${receipt.commodity}-${receipt.variety}`,
            quantityKg: receipt.quantityKg,
            supplierId: receipt.supplierId,
            vehicleNumber: receipt.vehicleNumber,
            receivedAt: receipt.receivedAt,
            status: receipt.status,
          },
          ConditionExpression: 'attribute_not_exists(PK)',
        },
      },
      // 3. Put Stock Movement Ledger
      {
        Put: {
          TableName: TABLE_NAME,
          Item: {
            PK: `GODOWN#${movement.godownId}`,
            SK: `MOVEMENT#${movement.timestamp}#${movement.movementId}`,
            movementId: movement.movementId,
            godownId: movement.godownId,
            type: movement.type,
            commodity: movement.commodity,
            variety: movement.variety,
            sku: movement.sku || `${movement.commodity}-${movement.variety}`,
            quantityKg: movement.quantityKg,
            referenceId: movement.referenceId,
            timestamp: movement.timestamp,
          },
          ConditionExpression: 'attribute_not_exists(PK) AND attribute_not_exists(SK)',
        },
      },
      // 4. Upsert Commodity Inventory
      {
        Update: {
          TableName: TABLE_NAME,
          Key: {
            PK: `GODOWN#${receipt.godownId}`,
            SK: `INVENTORY#${commodityUpper}#${varietyUpper}`,
          },
          UpdateExpression:
            'SET quantityKg = if_not_exists(quantityKg, :zero) + :qty, reservedQuantityKg = if_not_exists(reservedQuantityKg, :zero), commodity = :commodity, variety = :variety, sku = :sku, godownId = :godownId, updatedAt = :now',
          ExpressionAttributeValues: {
            ':qty': receipt.quantityKg,
            ':zero': 0,
            ':commodity': receipt.commodity,
            ':variety': receipt.variety,
            ':sku': receipt.sku || `${receipt.commodity}-${receipt.variety}`,
            ':godownId': receipt.godownId,
            ':now': now,
          },
        },
      },
    ];

    // 5. Optional Idempotency Lock
    if (idempotencyRecord) {
      transactItems.push({
        Put: {
          TableName: TABLE_NAME,
          Item: {
            PK: `IDEMPOTENCY#${idempotencyRecord.idempotencyKey}`,
            SK: 'RECORD',
            idempotencyKey: idempotencyRecord.idempotencyKey,
            responseCode: idempotencyRecord.responseCode,
            responseBody: idempotencyRecord.responseBody,
            createdAt: idempotencyRecord.createdAt,
            ttl: idempotencyRecord.ttl,
          },
          ConditionExpression: 'attribute_not_exists(PK)',
        },
      });
    }

    try {
      await dynamoDbClient.send(
        new TransactWriteCommand({
          TransactItems: transactItems,
        })
      );
      logger.info('Inward receipt transaction completed successfully', {
        receiptId: receipt.receiptId,
        godownId: receipt.godownId,
        quantityKg: receipt.quantityKg,
      });
    } catch (error) {
      if (error instanceof TransactionCanceledException) {
        const cancellationReasons = error.CancellationReasons || [];
        logger.warn('Inward receipt transaction canceled', { cancellationReasons });

        // Check first item (Godown metadata condition: exists and availableCapacityKg >= qty)
        const godownCheck = cancellationReasons[0]?.Code;
        if (godownCheck === 'ConditionalCheckFailed') {
          throw new CapacityExceededError(receipt.godownId, receipt.quantityKg, 0);
        }

        // Check idempotency lock item
        if (idempotencyRecord && cancellationReasons[4]?.Code === 'ConditionalCheckFailed') {
          throw new IdempotencyConflictError(idempotencyRecord.idempotencyKey);
        }

        throw new ConcurrencyConflictError('Transaction cancelled due to concurrent conflict. Please retry.');
      }
      throw error;
    }
  }

  /**
   * Atomically executes the Outward Dispatch Transaction:
   * 1. Decrement Commodity Inventory with condition: attribute_exists(PK) AND quantityKg >= dispatchQty
   * 2. Update Godown Capacity: currentStockKg -= dispatchQty, availableCapacityKg += dispatchQty
   * 3. Put Dispatch Record with status PENDING & GSI1 keys
   * 4. Put Movement Ledger (type DISPATCH)
   * 5. Put Idempotency Record if key provided
   */
  async executeOutwardDispatchTransaction(params: ExecuteOutwardDispatchParams): Promise<void> {
    const { dispatch, movement, idempotencyRecord } = params;
    const now = new Date().toISOString();
    const commodityUpper = dispatch.commodity.toUpperCase();
    const varietyUpper = dispatch.variety.toUpperCase();

    const transactItems: NonNullable<TransactWriteCommandInput['TransactItems']> = [
      // 1. Decrement Inventory with strict stock availability check
      {
        Update: {
          TableName: TABLE_NAME,
          Key: {
            PK: `GODOWN#${dispatch.godownId}`,
            SK: `INVENTORY#${commodityUpper}#${varietyUpper}`,
          },
          UpdateExpression: 'SET quantityKg = quantityKg - :dispatchQty, updatedAt = :now',
          ConditionExpression: 'attribute_exists(PK) AND quantityKg >= :dispatchQty',
          ExpressionAttributeValues: {
            ':dispatchQty': dispatch.quantityKg,
            ':now': now,
          },
        },
      },
      // 2. Decrement Godown Total Stock & Increment Available Capacity
      {
        Update: {
          TableName: TABLE_NAME,
          Key: {
            PK: `GODOWN#${dispatch.godownId}`,
            SK: 'METADATA',
          },
          UpdateExpression:
            'SET currentStockKg = currentStockKg - :dispatchQty, availableCapacityKg = availableCapacityKg + :dispatchQty, updatedAt = :now',
          ConditionExpression: 'attribute_exists(PK) AND currentStockKg >= :dispatchQty',
          ExpressionAttributeValues: {
            ':dispatchQty': dispatch.quantityKg,
            ':now': now,
          },
        },
      },
      // 3. Put Dispatch Record
      {
        Put: {
          TableName: TABLE_NAME,
          Item: {
            PK: `DISPATCH#${dispatch.dispatchId}`,
            SK: 'METADATA',
            GSI1PK: `GODOWN#${dispatch.godownId}`,
            GSI1SK: `STATUS#PENDING#DATE#${dispatch.createdAt}`,
            dispatchId: dispatch.dispatchId,
            godownId: dispatch.godownId,
            commodity: dispatch.commodity,
            variety: dispatch.variety,
            sku: dispatch.sku || `${dispatch.commodity}-${dispatch.variety}`,
            quantityKg: dispatch.quantityKg,
            buyerId: dispatch.buyerId,
            vehicleNumber: dispatch.vehicleNumber,
            status: dispatch.status,
            createdAt: dispatch.createdAt,
          },
          ConditionExpression: 'attribute_not_exists(PK)',
        },
      },
      // 4. Put Stock Movement Ledger
      {
        Put: {
          TableName: TABLE_NAME,
          Item: {
            PK: `GODOWN#${movement.godownId}`,
            SK: `MOVEMENT#${movement.timestamp}#${movement.movementId}`,
            movementId: movement.movementId,
            godownId: movement.godownId,
            type: movement.type,
            commodity: movement.commodity,
            variety: movement.variety,
            sku: movement.sku || `${movement.commodity}-${movement.variety}`,
            quantityKg: movement.quantityKg,
            referenceId: movement.referenceId,
            timestamp: movement.timestamp,
          },
          ConditionExpression: 'attribute_not_exists(PK) AND attribute_not_exists(SK)',
        },
      },
    ];

    // 5. Optional Idempotency Lock
    if (idempotencyRecord) {
      transactItems.push({
        Put: {
          TableName: TABLE_NAME,
          Item: {
            PK: `IDEMPOTENCY#${idempotencyRecord.idempotencyKey}`,
            SK: 'RECORD',
            idempotencyKey: idempotencyRecord.idempotencyKey,
            responseCode: idempotencyRecord.responseCode,
            responseBody: idempotencyRecord.responseBody,
            createdAt: idempotencyRecord.createdAt,
            ttl: idempotencyRecord.ttl,
          },
          ConditionExpression: 'attribute_not_exists(PK)',
        },
      });
    }

    try {
      await dynamoDbClient.send(
        new TransactWriteCommand({
          TransactItems: transactItems,
        })
      );
      logger.info('Outward dispatch transaction completed successfully', {
        dispatchId: dispatch.dispatchId,
        godownId: dispatch.godownId,
        quantityKg: dispatch.quantityKg,
      });
    } catch (error) {
      if (error instanceof TransactionCanceledException) {
        const cancellationReasons = error.CancellationReasons || [];
        logger.warn('Outward dispatch transaction canceled', { cancellationReasons });

        // Item 0 is Inventory Check
        if (cancellationReasons[0]?.Code === 'ConditionalCheckFailed') {
          throw new InsufficientStockError(
            dispatch.godownId,
            dispatch.commodity,
            dispatch.variety,
            dispatch.quantityKg,
            0
          );
        }

        // Item 1 is Godown Check
        if (cancellationReasons[1]?.Code === 'ConditionalCheckFailed') {
          throw new GodownNotFoundError(dispatch.godownId);
        }

        // Item 4 is Idempotency Lock
        if (idempotencyRecord && cancellationReasons[4]?.Code === 'ConditionalCheckFailed') {
          throw new IdempotencyConflictError(idempotencyRecord.idempotencyKey);
        }

        throw new ConcurrencyConflictError('Dispatch transaction failed due to concurrent modification conflict.');
      }
      throw error;
    }
  }
}

export const inventoryRepository = new InventoryRepository();
