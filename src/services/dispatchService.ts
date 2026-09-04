import { SendMessageCommand } from '@aws-sdk/client-sqs';
import { v4 as uuidv4 } from 'uuid';
import type {
  Dispatch,
  DispatchJobMessage,
  DispatchStatus,
  IdempotencyRecord,
  StockMovement,
} from '../domain/models.js';
import {
  DispatchNotFoundError,
  GodownNotFoundError,
  InsufficientStockError,
} from '../domain/errors.js';
import type { CreateDispatchInput, DispatchJobMessagePayload } from '../validation/schemas.js';
import { godownRepository, GodownRepository } from '../repositories/godownRepository.js';
import { inventoryRepository, InventoryRepository } from '../repositories/inventoryRepository.js';
import { dispatchRepository, DispatchRepository } from '../repositories/dispatchRepository.js';
import { idempotencyRepository, IdempotencyRepository } from '../repositories/idempotencyRepository.js';
import { sqsClient, DISPATCH_QUEUE_URL } from '../utils/sqsClient.js';
import { logger } from '../utils/logger.js';
import { metrics, MetricUnit } from '../utils/metrics.js';

export class DispatchService {
  constructor(
    private readonly godownRepo: GodownRepository = godownRepository,
    private readonly inventoryRepo: InventoryRepository = inventoryRepository,
    private readonly dispatchRepo: DispatchRepository = dispatchRepository,
    private readonly idempotencyRepo: IdempotencyRepository = idempotencyRepository,
    private readonly sqs = sqsClient,
    private readonly queueUrl: string = DISPATCH_QUEUE_URL
  ) {}

  /**
   * Retrieves a dispatch record by ID
   */
  async getDispatch(dispatchId: string): Promise<Dispatch> {
    const dispatch = await this.dispatchRepo.getDispatchById(dispatchId);
    if (!dispatch) {
      throw new DispatchNotFoundError(dispatchId);
    }
    return dispatch;
  }

  /**
   * Lists dispatches by godown and status
   */
  async listDispatches(
    godownId: string,
    status?: DispatchStatus,
    limit: number = 50
  ): Promise<Dispatch[]> {
    const godown = await this.godownRepo.getGodownById(godownId);
    if (!godown) {
      throw new GodownNotFoundError(godownId);
    }
    return this.dispatchRepo.listDispatchesByGodownAndStatus(godownId, status, limit);
  }

  /**
   * Executes outward dispatch flow:
   * 1. Checks idempotency
   * 2. Validates commodity stock
   * 3. Executes atomic TransactWriteItems
   * 4. Enqueues background dispatch job to SQS
   */
  async createDispatch(
    godownId: string,
    input: CreateDispatchInput,
    idempotencyKey?: string
  ): Promise<{ dispatch: Dispatch; idempotentReplay: boolean }> {
    // 1. Check Idempotency
    if (idempotencyKey) {
      const cached = await this.idempotencyRepo.getIdempotencyRecord(idempotencyKey);
      if (cached) {
        logger.info('Idempotency hit for outward dispatch', { idempotencyKey });
        return {
          dispatch: JSON.parse(cached.responseBody) as Dispatch,
          idempotentReplay: true,
        };
      }
    }

    // 2. Pre-verify godown existence
    const godown = await this.godownRepo.getGodownById(godownId);
    if (!godown) {
      throw new GodownNotFoundError(godownId);
    }

    // 3. Pre-verify available stock for the commodity
    const inventory = await this.inventoryRepo.getInventoryItem(
      godownId,
      input.commodity,
      input.variety
    );

    const availableStock = inventory?.quantityKg || 0;
    if (availableStock < input.quantityKg) {
      throw new InsufficientStockError(
        godownId,
        input.commodity,
        input.variety,
        input.quantityKg,
        availableStock
      );
    }

    // 4. Prepare Domain Entities
    const now = new Date().toISOString();
    const dispatchId = `DSP-${uuidv4().substring(0, 8).toUpperCase()}`;
    const movementId = `MOV-${uuidv4().substring(0, 8).toUpperCase()}`;

    const dispatch: Dispatch = {
      dispatchId,
      godownId,
      commodity: input.commodity,
      variety: input.variety,
      sku: `${input.commodity}-${input.variety}`,
      quantityKg: input.quantityKg,
      buyerId: input.buyerId,
      vehicleNumber: input.vehicleNumber,
      status: 'PENDING',
      createdAt: now,
    };

    const movement: StockMovement = {
      movementId,
      godownId,
      type: 'DISPATCH',
      commodity: input.commodity,
      variety: input.variety,
      sku: `${input.commodity}-${input.variety}`,
      quantityKg: input.quantityKg,
      referenceId: dispatchId,
      timestamp: now,
    };

    // 5. Prepare Idempotency Record (24 hours TTL)
    let idempotencyRecord: IdempotencyRecord | undefined = undefined;
    if (idempotencyKey) {
      const ttl = Math.floor(Date.now() / 1000) + 86400; // 24 hours
      idempotencyRecord = {
        idempotencyKey,
        responseCode: 202,
        responseBody: JSON.stringify(dispatch),
        createdAt: now,
        ttl,
      };
    }

    // 6. Execute Atomic Transaction in DynamoDB
    await this.inventoryRepo.executeOutwardDispatchTransaction({
      dispatch,
      movement,
      idempotencyRecord,
    });

    // 7. Enqueue Dispatch Job to SQS for async downstream processing
    const jobMessage: DispatchJobMessage = {
      dispatchId: dispatch.dispatchId,
      godownId: dispatch.godownId,
      commodity: dispatch.commodity,
      variety: dispatch.variety,
      quantityKg: dispatch.quantityKg,
      buyerId: dispatch.buyerId,
      vehicleNumber: dispatch.vehicleNumber,
      timestamp: now,
    };

    if (this.queueUrl) {
      try {
        await this.sqs.send(
          new SendMessageCommand({
            QueueUrl: this.queueUrl,
            MessageBody: JSON.stringify(jobMessage),
            MessageAttributes: {
              DispatchId: { DataType: 'String', StringValue: dispatch.dispatchId },
              GodownId: { DataType: 'String', StringValue: dispatch.godownId },
            },
          })
        );
        logger.info('Dispatched SQS job successfully', { dispatchId: dispatch.dispatchId });
      } catch (sqsErr) {
        logger.error('Failed to send message to SQS DispatchQueue', {
          dispatchId: dispatch.dispatchId,
          error: sqsErr,
        });
        // We log error; the dispatch status remains PENDING and can be reconciled/redriven.
      }
    } else {
      logger.warn('DISPATCH_QUEUE_URL not configured. SQS enqueue skipped.');
    }

    metrics.addMetric('GrainDispatchedKg', MetricUnit.Count, input.quantityKg);
    metrics.addMetric('DispatchesCreated', MetricUnit.Count, 1);

    return {
      dispatch,
      idempotentReplay: false,
    };
  }

  /**
   * Processes a background dispatch message consumed from SQS
   */
  async processDispatchJob(job: DispatchJobMessagePayload): Promise<void> {
    logger.info('Processing async dispatch fulfillment job', {
      dispatchId: job.dispatchId,
      godownId: job.godownId,
      quantityKg: job.quantityKg,
    });

    // 1. Verify dispatch exists and is in PENDING state
    const dispatch = await this.getDispatch(job.dispatchId);
    if (dispatch.status === 'PROCESSED') {
      logger.info('Dispatch is already processed. Skipping duplicate.', {
        dispatchId: job.dispatchId,
      });
      return;
    }

    // 2. Perform external system synchronization (e.g. Weighbridge Sync, ERP Notification)
    await this.syncWithExternalSystems(job);

    // 3. Update Dispatch Status to PROCESSED
    const processedAt = new Date().toISOString();
    await this.dispatchRepo.updateDispatchStatus(job.dispatchId, 'PROCESSED', processedAt);

    metrics.addMetric('DispatchesProcessed', MetricUnit.Count, 1);
    metrics.addMetric('DispatchFulfillmentKg', MetricUnit.Count, job.quantityKg);

    logger.info('Dispatch fulfillment completed successfully', {
      dispatchId: job.dispatchId,
      processedAt,
    });
  }

  /**
   * Simulates downstream integration with automated weighbridge hardware and ERP systems
   */
  private async syncWithExternalSystems(job: DispatchJobMessagePayload): Promise<void> {
    logger.debug('Syncing dispatch with weighbridge system and enterprise ERP', {
      dispatchId: job.dispatchId,
      vehicleNumber: job.vehicleNumber,
    });

    // In a production deployment, this invokes external REST/gRPC endpoints or enterprise bus.
    // We execute deterministic simulated latency.
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
}

export const dispatchService = new DispatchService();
