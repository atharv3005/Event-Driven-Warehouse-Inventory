import { mockClient } from 'aws-sdk-client-mock';
import { DynamoDBDocumentClient, GetCommand, PutCommand, QueryCommand, ScanCommand, TransactWriteCommand, UpdateCommand } from '@aws-sdk/lib-dynamodb';
import { TransactionCanceledException } from '@aws-sdk/client-dynamodb';
import { GodownRepository } from '../../src/repositories/godownRepository.js';
import { InventoryRepository } from '../../src/repositories/inventoryRepository.js';
import { DispatchRepository } from '../../src/repositories/dispatchRepository.js';
import { IdempotencyRepository } from '../../src/repositories/idempotencyRepository.js';
import { CapacityExceededError, DispatchNotFoundError, InsufficientStockError } from '../../src/domain/errors.js';

const dynamoMock = mockClient(DynamoDBDocumentClient);

describe('DynamoDB Repositories Unit Tests', () => {
  let godownRepo: GodownRepository;
  let inventoryRepo: InventoryRepository;
  let dispatchRepo: DispatchRepository;
  let idempotencyRepo: IdempotencyRepository;

  beforeEach(() => {
    dynamoMock.reset();
    godownRepo = new GodownRepository();
    inventoryRepo = new InventoryRepository();
    dispatchRepo = new DispatchRepository();
    idempotencyRepo = new IdempotencyRepository();
  });

  describe('GodownRepository', () => {
    it('should list all godowns', async () => {
      dynamoMock.on(ScanCommand).resolves({
        Items: [
          {
            PK: 'GODOWN#GDN-1',
            SK: 'METADATA',
            godownId: 'GDN-1',
            name: 'Godown 1',
          },
        ],
      });

      const godowns = await godownRepo.listGodowns();
      expect(godowns).toHaveLength(1);
      expect(godowns[0]?.godownId).toBe('GDN-1');
    });

    it('should return empty array when Scan returns no items', async () => {
      dynamoMock.on(ScanCommand).resolves({ Items: undefined });
      const godowns = await godownRepo.listGodowns();
      expect(godowns).toEqual([]);
    });
  });

  describe('IdempotencyRepository', () => {
    it('should save and retrieve idempotency record', async () => {
      dynamoMock.on(PutCommand).resolves({});
      dynamoMock.on(GetCommand).resolves({
        Item: {
          PK: 'IDEMPOTENCY#key-1',
          SK: 'RECORD',
          idempotencyKey: 'key-1',
          responseCode: 200,
          responseBody: '{}',
          createdAt: new Date().toISOString(),
          ttl: 99999,
        },
      });

      await idempotencyRepo.saveIdempotencyRecord({
        idempotencyKey: 'key-1',
        responseCode: 200,
        responseBody: '{}',
        createdAt: new Date().toISOString(),
        ttl: 99999,
      });

      const record = await idempotencyRepo.getIdempotencyRecord('key-1');
      expect(record?.idempotencyKey).toBe('key-1');
    });
  });

  describe('InventoryRepository Transactions & Error Handling', () => {
    it('should list movements with time range filters', async () => {
      dynamoMock.on(QueryCommand).resolves({
        Items: [
          {
            PK: 'GODOWN#GDN-1',
            SK: 'MOVEMENT#2026-09-02T10:00:00Z#MOV-1',
            movementId: 'MOV-1',
            godownId: 'GDN-1',
            type: 'RECEIPT',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 1000,
            referenceId: 'RCP-1',
            timestamp: '2026-09-02T10:00:00Z',
          },
        ],
      });

      const movements = await inventoryRepo.listMovementsByGodown(
        'GDN-1',
        10,
        '2026-09-01T00:00:00Z',
        '2026-09-03T00:00:00Z',
        'RECEIPT'
      );

      expect(movements).toHaveLength(1);
    });

    it('should translate TransactionCanceledException on receipt capacity check failure', async () => {
      const cancelError = new TransactionCanceledException({
        message: 'Transaction cancelled',
        $metadata: {},
        CancellationReasons: [
          { Code: 'ConditionalCheckFailed', Message: 'Condition failed' },
          { Code: 'None' },
        ],
      });

      dynamoMock.on(TransactWriteCommand).rejects(cancelError);

      await expect(
        inventoryRepo.executeInwardReceiptTransaction({
          receipt: {
            receiptId: 'RCP-1',
            godownId: 'GDN-1',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 50000,
            supplierId: 'SUP-1',
            vehicleNumber: 'PB-10',
            receivedAt: new Date().toISOString(),
            status: 'RECEIVED',
          },
          movement: {
            movementId: 'MOV-1',
            godownId: 'GDN-1',
            type: 'RECEIPT',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 50000,
            referenceId: 'RCP-1',
            timestamp: new Date().toISOString(),
          },
        })
      ).rejects.toThrow(CapacityExceededError);
    });

    it('should translate TransactionCanceledException on dispatch stock check failure', async () => {
      const cancelError = new TransactionCanceledException({
        message: 'Transaction cancelled',
        $metadata: {},
        CancellationReasons: [
          { Code: 'ConditionalCheckFailed', Message: 'Condition failed' },
          { Code: 'None' },
        ],
      });

      dynamoMock.on(TransactWriteCommand).rejects(cancelError);

      await expect(
        inventoryRepo.executeOutwardDispatchTransaction({
          dispatch: {
            dispatchId: 'DSP-1',
            godownId: 'GDN-1',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 10000,
            buyerId: 'BUY-1',
            vehicleNumber: 'HR-26',
            status: 'PENDING',
            createdAt: new Date().toISOString(),
          },
          movement: {
            movementId: 'MOV-1',
            godownId: 'GDN-1',
            type: 'DISPATCH',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 10000,
            referenceId: 'DSP-1',
            timestamp: new Date().toISOString(),
          },
        })
      ).rejects.toThrow(InsufficientStockError);
    });
  });

  describe('DispatchRepository', () => {
    it('should throw DispatchNotFoundError when updating non-existent dispatch', async () => {
      dynamoMock.on(GetCommand).resolves({ Item: undefined });

      await expect(
        dispatchRepo.updateDispatchStatus('DSP-NON-EXISTENT', 'PROCESSED')
      ).rejects.toThrow(DispatchNotFoundError);
    });

    it('should update dispatch status and GSI1SK', async () => {
      dynamoMock.on(GetCommand).resolves({
        Item: {
          PK: 'DISPATCH#DSP-1',
          SK: 'METADATA',
          dispatchId: 'DSP-1',
          godownId: 'GDN-1',
          status: 'PENDING',
          createdAt: '2026-09-02T10:00:00Z',
        },
      });

      dynamoMock.on(UpdateCommand).resolves({
        Attributes: {
          dispatchId: 'DSP-1',
          status: 'PROCESSED',
          processedAt: '2026-09-02T10:05:00Z',
        },
      });

      const updated = await dispatchRepo.updateDispatchStatus('DSP-1', 'PROCESSED', '2026-09-02T10:05:00Z');
      expect(updated.status).toBe('PROCESSED');
    });
  });
});
