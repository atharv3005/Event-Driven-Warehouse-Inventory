import type { APIGatewayProxyEvent, APIGatewayProxyResult, Context } from 'aws-lambda';
import { inventoryService } from '../services/inventoryService.js';
import { QueryMovementsSchema, validatePayload } from '../validation/schemas.js';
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

    const queryParams = event.queryStringParameters || {};
    const validatedQuery = validatePayload(QueryMovementsSchema, queryParams);

    const movements = await inventoryService.getMovements(godownId, validatedQuery);
    return ok(movements);
  } catch (error) {
    return handleError(error);
  }
};
