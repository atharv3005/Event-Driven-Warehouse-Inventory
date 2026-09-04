import type { SQSEvent, SQSBatchResponse, SQSBatchItemFailure, Context } from 'aws-lambda';
import { DispatchJobMessageSchema, validatePayload } from '../validation/schemas.js';
import { dispatchService } from '../services/dispatchService.js';
import { logger } from '../utils/logger.js';
import { metrics } from '../utils/metrics.js';

export const handler = async (
  event: SQSEvent,
  context: Context
): Promise<SQSBatchResponse> => {
  logger.addContext(context);
  logger.info('Processing SQS dispatch batch', { recordCount: event.Records.length });

  const batchItemFailures: SQSBatchItemFailure[] = [];

  for (const record of event.Records) {
    try {
      logger.info('Consuming dispatch message', {
        messageId: record.messageId,
        approximateReceiveCount: record.attributes.ApproximateReceiveCount,
      });

      const body = JSON.parse(record.body);
      const validatedJob = validatePayload(DispatchJobMessageSchema, body);

      await dispatchService.processDispatchJob(validatedJob);

      logger.info('Successfully processed dispatch message', {
        messageId: record.messageId,
        dispatchId: validatedJob.dispatchId,
      });
    } catch (error) {
      logger.error('Failed to process dispatch message. Marking for SQS retry.', {
        messageId: record.messageId,
        error,
      });

      batchItemFailures.push({ itemIdentifier: record.messageId });
    }
  }

  metrics.publishStoredMetrics();

  logger.info('Completed SQS dispatch batch processing', {
    totalRecords: event.Records.length,
    failedRecords: batchItemFailures.length,
  });

  return {
    batchItemFailures,
  };
};
