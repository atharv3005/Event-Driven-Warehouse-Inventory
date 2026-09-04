import type { APIGatewayProxyEvent, APIGatewayProxyResult, Context } from 'aws-lambda';
import { CreateGodownSchema, validatePayload } from '../validation/schemas.js';
import { inventoryService } from '../services/inventoryService.js';
import { created, handleError } from '../utils/response.js';
import { logger } from '../utils/logger.js';
import { metrics } from '../utils/metrics.js';

export const handler = async (
  event: APIGatewayProxyEvent,
  context: Context
): Promise<APIGatewayProxyResult> => {
  logger.addContext(context);
  logger.info('Received create godown request', { path: event.path, httpMethod: event.httpMethod });

  try {
    const rawBody = event.body ? JSON.parse(event.body) : {};
    const input = validatePayload(CreateGodownSchema, rawBody);

    const godown = await inventoryService.createGodown(input);

    metrics.publishStoredMetrics();
    return created(godown);
  } catch (error) {
    return handleError(error);
  }
};
