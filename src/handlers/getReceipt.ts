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
  const receiptId = event.pathParameters?.receiptId;

  try {
    if (!receiptId) {
      throw new ValidationError('Path parameter receiptId is required');
    }

    const receipt = await inventoryService.getReceipt(receiptId);
    return ok(receipt);
  } catch (error) {
    return handleError(error);
  }
};
