import { mockClient } from 'aws-sdk-client-mock';
import { DynamoDBDocumentClient, GetCommand, PutCommand, QueryCommand, TransactWriteCommand } from '@aws-sdk/lib-dynamodb';
import { SQSClient, SendMessageCommand } from '@aws-sdk/client-sqs';
import { InventoryService } from '../../src/services/inventoryService.js';
import { DispatchService } from '../../src/services/dispatchService.js';
import { GodownRepository } from '../../src/repositories/godownRepository.js';
import { InventoryRepository } from '../../src/repositories/inventoryRepository.js';
import { DispatchRepository } from '../../src/repositories/dispatchRepository.js';
import { IdempotencyRepository } from '../../src/repositories/idempotencyRepository.js';
import { CapacityExceededError, GodownNotFoundError, InsufficientStockError } from '../../src/domain/errors.js';
import type { Godown } from '../../src/domain/models.js';

const dynamoMock = mockClient(DynamoDBDocumentClient);
const sqsMock = mockClient(SQSClient);

describe('Inventory & Dispatch Services Unit Tests', () => {
  let inventoryService: InventoryService;
  let dispatchService: DispatchService;
  let godownRepo: GodownRepository;
  let inventoryRepo: InventoryRepository;
  let dispatchRepo: DispatchRepository;
  let idempotencyRepo: IdempotencyRepository;

  beforeEach(() => {
    dynamoMock.reset();
    sqsMock.reset();

    godownRepo = new GodownRepository();
    inventoryRepo = new InventoryRepository();
    dispatchRepo = new DispatchRepository();
    idempotencyRepo = new IdempotencyRepository();

    inventoryService = new InventoryService(godownRepo, inventoryRepo, idempotencyRepo);
    dispatchService = new DispatchService(
      godownRepo,
      inventoryRepo,
      dispatchRepo,
      idempotencyRepo,
      sqsMock as unknown as SQSClient,
      'https://sqs.us-east-1.amazonaws.com/123456789012/GrainOS-DispatchQueue'
    );
  });

  describe('Godown Management', () => {
    it('should successfully create a new godown', async () => {
      dynamoMock.on(PutCommand).resolves({});

      const result = await inventoryService.createGodown({
        name: 'Warehouse North',
        location: 'Punjab, India',
        capacityKg: 100000,
      });

      expect(result.name).toBe('Warehouse North');
      expect(result.capacityKg).toBe(100000);
      expect(result.availableCapacityKg).toBe(100000);
      expect(result.currentStockKg).toBe(0);
      expect(result.godownId).toMatch(/^GDN-/);
    });

    it('should retrieve existing godown by id', async () => {
      const mockGodown: Godown = {
        godownId: 'GDN-TEST-01',
        name: 'Warehouse South',
        location: 'Tamil Nadu',
        capacityKg: 200000,
        currentStockKg: 50000,
        availableCapacityKg: 150000,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };

      dynamoMock.on(GetCommand).resolves({
        Item: {
          PK: `GODOWN#${mockGodown.godownId}`,
          SK: 'METADATA',
          ...mockGodown,
        },
      });

      const result = await inventoryService.getGodown('GDN-TEST-01');
      expect(result.godownId).toBe('GDN-TEST-01');
      expect(result.currentStockKg).toBe(50000);
    });

    it('should throw GodownNotFoundError when godown does not exist', async () => {
      dynamoMock.on(GetCommand).resolves({ Item: undefined });

      await expect(inventoryService.getGodown('GDN-NON-EXISTENT')).rejects.toThrow(
        GodownNotFoundError
      );
    });
  });

  describe('Inward Grain Receipt Flow', () => {
    it('should reject receipt when quantity exceeds available capacity', async () => {
      const mockGodown: Godown = {
        godownId: 'GDN-TEST-01',
        name: 'Warehouse South',
        location: 'Tamil Nadu',
        capacityKg: 100000,
        currentStockKg: 90000,
        availableCapacityKg: 10000,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };

      // Mock Godown lookup
      dynamoMock.on(GetCommand).resolves({
        Item: {
          PK: `GODOWN#${mockGodown.godownId}`,
          SK: 'METADATA',
          ...mockGodown,
        },
      });

      await expect(
        inventoryService.createReceipt('GDN-TEST-01', {
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 25000, // Exceeds 10,000 available
          supplierId: 'SUP-01',
          vehicleNumber: 'PB-10-1234',
        })
      ).rejects.toThrow(CapacityExceededError);
    });

    it('should execute atomic transaction for valid inward receipt', async () => {
      const mockGodown: Godown = {
        godownId: 'GDN-TEST-01',
        name: 'Warehouse South',
        location: 'Tamil Nadu',
        capacityKg: 100000,
        currentStockKg: 20000,
        availableCapacityKg: 80000,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: `GODOWN#${mockGodown.godownId}`,
            SK: 'METADATA',
            ...mockGodown,
          },
        });

      dynamoMock.on(TransactWriteCommand).resolves({});

      const result = await inventoryService.createReceipt('GDN-TEST-01', {
        commodity: 'WHEAT',
        variety: 'SHARBATI',
        quantityKg: 15000,
        supplierId: 'SUP-01',
        vehicleNumber: 'PB-10-1234',
      });

      expect(result.idempotentReplay).toBe(false);
      expect(result.receipt.receiptId).toMatch(/^RCP-/);
      expect(result.receipt.quantityKg).toBe(15000);
      expect(result.receipt.status).toBe('RECEIVED');
    });

    it('should return cached response when idempotency key is replayed', async () => {
      const cachedReceipt = {
        receiptId: 'RCP-EXISTING-01',
        godownId: 'GDN-TEST-01',
        commodity: 'WHEAT',
        variety: 'SHARBATI',
        quantityKg: 15000,
        supplierId: 'SUP-01',
        vehicleNumber: 'PB-10-1234',
        receivedAt: new Date().toISOString(),
        status: 'RECEIVED',
      };

      // Mock idempotency record found
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'IDEMPOTENCY#my-idempotency-key-1', SK: 'RECORD' },
        })
        .resolves({
          Item: {
            PK: 'IDEMPOTENCY#my-idempotency-key-1',
            SK: 'RECORD',
            idempotencyKey: 'my-idempotency-key-1',
            responseCode: 201,
            responseBody: JSON.stringify(cachedReceipt),
            createdAt: new Date().toISOString(),
            ttl: 12345678,
          },
        });

      const result = await inventoryService.createReceipt(
        'GDN-TEST-01',
        {
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 15000,
          supplierId: 'SUP-01',
          vehicleNumber: 'PB-10-1234',
        },
        'my-idempotency-key-1'
      );

      expect(result.idempotentReplay).toBe(true);
      expect(result.receipt.receiptId).toBe('RCP-EXISTING-01');
    });
  });

  describe('Outward Dispatch Flow', () => {
    it('should reject dispatch if available stock is insufficient', async () => {
      const mockGodown: Godown = {
        godownId: 'GDN-TEST-01',
        name: 'Warehouse South',
        location: 'Tamil Nadu',
        capacityKg: 100000,
        currentStockKg: 50000,
        availableCapacityKg: 50000,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };

      // Mock Godown lookup
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: `GODOWN#${mockGodown.godownId}`,
            SK: 'METADATA',
            ...mockGodown,
          },
        });

      // Mock inventory lookup: only 5000 kg available
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'INVENTORY#WHEAT#SHARBATI' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-TEST-01',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            godownId: 'GDN-TEST-01',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 5000,
            reservedQuantityKg: 0,
            updatedAt: new Date().toISOString(),
          },
        });

      await expect(
        dispatchService.createDispatch('GDN-TEST-01', {
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 10000, // Requests 10,000 when only 5,000 exist
          buyerId: 'BUYER-01',
          vehicleNumber: 'HR-26-9999',
        })
      ).rejects.toThrow(InsufficientStockError);
    });

    it('should atomically process dispatch and publish SQS message', async () => {
      const mockGodown: Godown = {
        godownId: 'GDN-TEST-01',
        name: 'Warehouse South',
        location: 'Tamil Nadu',
        capacityKg: 100000,
        currentStockKg: 50000,
        availableCapacityKg: 50000,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: `GODOWN#${mockGodown.godownId}`,
            SK: 'METADATA',
            ...mockGodown,
          },
        });

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'INVENTORY#WHEAT#SHARBATI' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-TEST-01',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            godownId: 'GDN-TEST-01',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 30000,
            reservedQuantityKg: 0,
            updatedAt: new Date().toISOString(),
          },
        });

      dynamoMock.on(TransactWriteCommand).resolves({});
      sqsMock.on(SendMessageCommand).resolves({ MessageId: 'sqs-msg-123' });

      const result = await dispatchService.createDispatch('GDN-TEST-01', {
        commodity: 'WHEAT',
        variety: 'SHARBATI',
        quantityKg: 10000,
        buyerId: 'BUYER-01',
        vehicleNumber: 'HR-26-9999',
      });

      expect(result.idempotentReplay).toBe(false);
      expect(result.dispatch.dispatchId).toMatch(/^DSP-/);
      expect(result.dispatch.status).toBe('PENDING');
      expect(sqsMock.calls()).toHaveLength(1);
    });
  });

  describe('Capacity Overview', () => {
    it('should calculate capacity utilization and breakdown correctly', async () => {
      const mockGodown: Godown = {
        godownId: 'GDN-TEST-01',
        name: 'Warehouse South',
        location: 'Tamil Nadu',
        capacityKg: 100000,
        currentStockKg: 75000,
        availableCapacityKg: 25000,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: `GODOWN#${mockGodown.godownId}`,
            SK: 'METADATA',
            ...mockGodown,
          },
        });

      dynamoMock.on(QueryCommand).resolves({
        Items: [
          {
            PK: 'GODOWN#GDN-TEST-01',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 50000,
            reservedQuantityKg: 0,
          },
          {
            PK: 'GODOWN#GDN-TEST-01',
            SK: 'INVENTORY#RICE#BASMATI',
            commodity: 'RICE',
            variety: 'BASMATI',
            quantityKg: 25000,
            reservedQuantityKg: 0,
          },
        ],
      });

      const overview = await inventoryService.getCapacityOverview('GDN-TEST-01');

      expect(overview.capacityKg).toBe(100000);
      expect(overview.currentStockKg).toBe(75000);
      expect(overview.availableCapacityKg).toBe(25000);
      expect(overview.utilizationPercentage).toBe(75);
      expect(overview.commoditiesBreakdown).toHaveLength(2);
    });

    it('should retrieve inventory for a specific SKU', async () => {
      const mockGodown: Godown = {
        godownId: 'GDN-TEST-01',
        name: 'Warehouse South',
        location: 'Tamil Nadu',
        capacityKg: 100000,
        currentStockKg: 50000,
        availableCapacityKg: 50000,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
      };

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: `GODOWN#${mockGodown.godownId}`,
            SK: 'METADATA',
            ...mockGodown,
          },
        });

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'INVENTORY#WHEAT#SHARBATI' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-TEST-01',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            godownId: 'GDN-TEST-01',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            sku: 'WHEAT-SHARBATI',
            quantityKg: 50000,
            reservedQuantityKg: 0,
            updatedAt: new Date().toISOString(),
          },
        });

      const item = await inventoryService.getInventoryBySku('GDN-TEST-01', 'WHEAT', 'SHARBATI');
      expect(item.commodity).toBe('WHEAT');
      expect(item.variety).toBe('SHARBATI');
      expect(item.quantityKg).toBe(50000);
    });
  });
});
