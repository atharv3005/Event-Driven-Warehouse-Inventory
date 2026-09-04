import type { DynamoDBStreamEvent, Context } from 'aws-lambda';
import { unmarshall } from '@aws-sdk/util-dynamodb';
import type { AttributeValue } from '@aws-sdk/client-dynamodb';
import type { StockMovement } from '../domain/models.js';
import { godownRepository } from '../repositories/godownRepository.js';
import { logger } from '../utils/logger.js';
import { metrics, MetricUnit } from '../utils/metrics.js';

// In-memory deduplication cache for recent events within execution context
const processedEventIds = new Set<string>();

export const handler = async (
  event: DynamoDBStreamEvent,
  context: Context
): Promise<void> => {
  logger.addContext(context);
  logger.info('Processing DynamoDB stream batch', { recordCount: event.Records.length });

  for (const record of event.Records) {
    // 1. Process only INSERT operations
    if (record.eventName !== 'INSERT') {
      logger.debug('Skipping non-INSERT stream record', { eventName: record.eventName });
      continue;
    }

    // 2. Event-level deduplication
    const eventId = record.eventID;
    if (eventId && processedEventIds.has(eventId)) {
      logger.info('Skipping duplicate stream event execution', { eventId });
      continue;
    }
    if (eventId) {
      processedEventIds.add(eventId);
      // Bound the set size to prevent memory leaks in warm containers
      if (processedEventIds.size > 5000) {
        processedEventIds.clear();
      }
    }

    // 3. Extract and unmarshall image
    const rawImage = record.dynamodb?.NewImage;
    if (!rawImage) {
      continue;
    }

    const unmarshalled = unmarshall(rawImage as Record<string, AttributeValue>);
    const sk = String(unmarshalled.SK || '');

    // 4. Filter for Movement records: SK begins with 'MOVEMENT#'
    if (!sk.startsWith('MOVEMENT#')) {
      logger.debug('Skipping non-movement record', { sk });
      continue;
    }

    const movement = unmarshalled as unknown as StockMovement;
    logger.info('Processing stock movement stream projection', {
      movementId: movement.movementId,
      godownId: movement.godownId,
      type: movement.type,
      commodity: movement.commodity,
      variety: movement.variety,
      quantityKg: movement.quantityKg,
    });

    // 5. Emit custom CloudWatch EMF metrics
    metrics.addMetric('StockMovementEvents', MetricUnit.Count, 1);

    if (movement.type === 'RECEIPT' || movement.type === 'GOODS_RECEIPT') {
      metrics.addMetric('StreamInwardReceivedKg', MetricUnit.Count, movement.quantityKg);
    } else if (movement.type === 'DISPATCH') {
      metrics.addMetric('StreamOutwardDispatchedKg', MetricUnit.Count, movement.quantityKg);
    }

    // 6. Aggregate consistency projection check
    try {
      const godown = await godownRepository.getGodownById(movement.godownId);
      if (godown) {
        const totalCalculated = godown.currentStockKg + godown.availableCapacityKg;
        const isConsistent = totalCalculated === godown.capacityKg;

        if (!isConsistent) {
          logger.error('CRITICAL: Godown capacity aggregate inconsistency detected!', {
            godownId: godown.godownId,
            capacityKg: godown.capacityKg,
            currentStockKg: godown.currentStockKg,
            availableCapacityKg: godown.availableCapacityKg,
            deltaKg: totalCalculated - godown.capacityKg,
          });
          metrics.addMetric('CapacityInconsistencyDetected', MetricUnit.Count, 1);
        } else {
          const utilizationPct =
            godown.capacityKg > 0 ? (godown.currentStockKg / godown.capacityKg) * 100 : 0;
          metrics.addMetric('GodownUtilizationPct', MetricUnit.Percent, utilizationPct);
        }
      }
    } catch (auditErr) {
      logger.warn('Failed to audit godown aggregate consistency during stream processing', {
        godownId: movement.godownId,
        error: auditErr,
      });
    }
  }

  metrics.publishStoredMetrics();
  logger.info('DynamoDB stream batch processing finished successfully');
};
