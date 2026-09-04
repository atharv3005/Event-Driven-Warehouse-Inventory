import { v4 as uuidv4 } from 'uuid';
import type {
  CapacityOverview,
  CommodityBreakdown,
  Godown,
  IdempotencyRecord,
  InventoryItem,
  Receipt,
  StockMovement,
} from '../domain/models.js';
import {
  CapacityExceededError,
  GodownNotFoundError,
  InventoryItemNotFoundError,
  ReceiptNotFoundError,
} from '../domain/errors.js';
import type { CreateGodownInput, CreateReceiptInput, QueryMovementsInput } from '../validation/schemas.js';
import { godownRepository, GodownRepository } from '../repositories/godownRepository.js';
import { inventoryRepository, InventoryRepository } from '../repositories/inventoryRepository.js';
import { idempotencyRepository, IdempotencyRepository } from '../repositories/idempotencyRepository.js';
import { logger } from '../utils/logger.js';
import { metrics, MetricUnit } from '../utils/metrics.js';

export class InventoryService {
  constructor(
    private readonly godownRepo: GodownRepository = godownRepository,
    private readonly inventoryRepo: InventoryRepository = inventoryRepository,
    private readonly idempotencyRepo: IdempotencyRepository = idempotencyRepository
  ) {}

  /**
   * Creates a new Godown
   */
  async createGodown(input: CreateGodownInput): Promise<Godown> {
    const now = new Date().toISOString();
    const godownId = `GDN-${uuidv4().substring(0, 8).toUpperCase()}`;

    const godown: Godown = {
      godownId,
      name: input.name,
      location: input.location,
      capacityKg: input.capacityKg,
      currentStockKg: 0,
      availableCapacityKg: input.capacityKg,
      createdAt: now,
      updatedAt: now,
    };

    const saved = await this.godownRepo.createGodown(godown);
    metrics.addMetric('GodownsCreated', MetricUnit.Count, 1);
    return saved;
  }

  /**
   * Retrieves Godown by ID
   */
  async getGodown(godownId: string): Promise<Godown> {
    const godown = await this.godownRepo.getGodownById(godownId);
    if (!godown) {
      throw new GodownNotFoundError(godownId);
    }
    return godown;
  }

  /**
   * Retrieves capacity overview with commodity breakdown
   */
  async getCapacityOverview(godownId: string): Promise<CapacityOverview> {
    const godown = await this.getGodown(godownId);
    const inventories = await this.inventoryRepo.listInventoryByGodown(godownId);

    const breakdown: CommodityBreakdown[] = inventories.map((item) => ({
      commodity: item.commodity,
      variety: item.variety,
      quantityKg: item.quantityKg,
      reservedQuantityKg: item.reservedQuantityKg || 0,
    }));

    const utilizationPercentage =
      godown.capacityKg > 0 ? Number(((godown.currentStockKg / godown.capacityKg) * 100).toFixed(2)) : 0;

    return {
      godownId: godown.godownId,
      name: godown.name,
      capacityKg: godown.capacityKg,
      currentStockKg: godown.currentStockKg,
      availableCapacityKg: godown.availableCapacityKg,
      utilizationPercentage,
      commoditiesBreakdown: breakdown,
    };
  }

  /**
   * Lists inventory items for a godown
   */
  async getInventory(godownId: string): Promise<InventoryItem[]> {
    // Verify godown exists
    await this.getGodown(godownId);
    return this.inventoryRepo.listInventoryByGodown(godownId);
  }

  /**
   * Retrieves specific inventory item (SKU / commodity + variety) for a godown
   */
  async getInventoryBySku(
    godownId: string,
    commodity: string,
    variety: string
  ): Promise<InventoryItem> {
    await this.getGodown(godownId);
    const item = await this.inventoryRepo.getInventoryItem(godownId, commodity, variety);
    if (!item) {
      throw new InventoryItemNotFoundError(godownId, commodity, variety);
    }
    return item;
  }

  /**
   * Lists stock movements ledger for a godown
   */
  async getMovements(godownId: string, query: QueryMovementsInput): Promise<StockMovement[]> {
    await this.getGodown(godownId);
    return this.inventoryRepo.listMovementsByGodown(
      godownId,
      query.limit,
      query.startTime,
      query.endTime,
      query.type
    );
  }

  /**
   * Retrieves receipt by ID
   */
  async getReceipt(receiptId: string): Promise<Receipt> {
    const receipt = await this.inventoryRepo.getReceiptById(receiptId);
    if (!receipt) {
      throw new ReceiptNotFoundError(receiptId);
    }
    return receipt;
  }

  /**
   * Processes inward grain receipt with transactional capacity check and idempotency
   */
  async createReceipt(
    godownId: string,
    input: CreateReceiptInput,
    idempotencyKey?: string
  ): Promise<{ receipt: Receipt; idempotentReplay: boolean }> {
    // 1. Idempotency Check
    if (idempotencyKey) {
      const cached = await this.idempotencyRepo.getIdempotencyRecord(idempotencyKey);
      if (cached) {
        logger.info('Idempotency hit for inward receipt', { idempotencyKey });
        return {
          receipt: JSON.parse(cached.responseBody) as Receipt,
          idempotentReplay: true,
        };
      }
    }

    // 2. Pre-check Godown & Capacity
    const godown = await this.getGodown(godownId);
    if (godown.availableCapacityKg < input.quantityKg) {
      throw new CapacityExceededError(godownId, input.quantityKg, godown.availableCapacityKg);
    }

    // 3. Prepare Domain Entities
    const now = new Date().toISOString();
    const receiptId = `RCP-${uuidv4().substring(0, 8).toUpperCase()}`;
    const movementId = `MOV-${uuidv4().substring(0, 8).toUpperCase()}`;

    const receipt: Receipt = {
      receiptId,
      godownId,
      commodity: input.commodity,
      variety: input.variety,
      sku: `${input.commodity}-${input.variety}`,
      quantityKg: input.quantityKg,
      supplierId: input.supplierId,
      vehicleNumber: input.vehicleNumber,
      receivedAt: now,
      status: 'RECEIVED',
    };

    const movement: StockMovement = {
      movementId,
      godownId,
      type: 'RECEIPT',
      commodity: input.commodity,
      variety: input.variety,
      sku: `${input.commodity}-${input.variety}`,
      quantityKg: input.quantityKg,
      referenceId: receiptId,
      timestamp: now,
    };

    // 4. Prepare Idempotency Record (24 hours TTL)
    let idempotencyRecord: IdempotencyRecord | undefined = undefined;
    if (idempotencyKey) {
      const ttl = Math.floor(Date.now() / 1000) + 86400; // 24 hours
      idempotencyRecord = {
        idempotencyKey,
        responseCode: 201,
        responseBody: JSON.stringify(receipt),
        createdAt: now,
        ttl,
      };
    }

    // 5. Execute Atomic DynamoDB Transaction
    await this.inventoryRepo.executeInwardReceiptTransaction({
      receipt,
      movement,
      idempotencyRecord,
    });

    metrics.addMetric('GrainReceivedKg', MetricUnit.Count, input.quantityKg);
    metrics.addMetric('ReceiptsCount', MetricUnit.Count, 1);

    return {
      receipt,
      idempotentReplay: false,
    };
  }
}

export const inventoryService = new InventoryService();
