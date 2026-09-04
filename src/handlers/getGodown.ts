import type { APIGatewayProxyEvent, APIGatewayProxyResult, Context } from 'aws-lambda';
import { inventoryService } from '../services/inventoryService.js';
import { godownRepository } from '../repositories/godownRepository.js';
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
    if (godownId) {
      const godown = await inventoryService.getGodown(godownId);
      return ok(godown);
    }

    // Administrative listing if no specific godownId is provided
    const godowns = await godownRepository.listGodowns();
    return ok(godowns);
  } catch (error) {
    if (!godownId && error instanceof ValidationError) {
      return handleError(error);
    }
    return handleError(error);
  }
};
