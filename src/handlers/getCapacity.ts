import type { APIGatewayProxyEvent, APIGatewayProxyResult, Context } from 'aws-lambda';
import { inventoryService } from '../services/inventoryService.js';
import { ok, handleError } from '../utils/response.js';
import { logger } from '../utils/logger.js';
import { ValidationError } from '../domain/errors.js';

export const handler = async (
  event: APIGatewayProxyEvent,
  context: Context
): Promise<APIGatewayProxyResult> => {
  logger.addContext(context);
  const godownId = event.pathParameters?.godownId;

  try {
    if (!godownId) {
      throw new ValidationError('Path parameter godownId is required');
    }

    const capacityOverview = await inventoryService.getCapacityOverview(godownId);
    return ok(capacityOverview);
  } catch (error) {
    return handleError(error);
  }
};
