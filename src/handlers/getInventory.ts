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

    // 1. Check path parameters for commodity & variety
    const pathCommodity = event.pathParameters?.commodity;
    const pathVariety = event.pathParameters?.variety;

    // 2. Check query string parameters
    const queryCommodity = event.queryStringParameters?.commodity;
    const queryVariety = event.queryStringParameters?.variety;
    const querySku = event.queryStringParameters?.sku;

    const commodity = pathCommodity || queryCommodity;
    const variety = pathVariety || queryVariety;

    if (commodity && variety) {
      const item = await inventoryService.getInventoryBySku(godownId, commodity, variety);
      return ok(item);
    }

    if (querySku && querySku.includes('-')) {
      const [skuCommodity, ...restVariety] = querySku.split('-');
      const skuVariety = restVariety.join('-');
      if (skuCommodity && skuVariety) {
        const item = await inventoryService.getInventoryBySku(godownId, skuCommodity, skuVariety);
        return ok(item);
      }
    }

    // 3. Default: return all inventory items for the godown
    const inventory = await inventoryService.getInventory(godownId);
    return ok(inventory);
  } catch (error) {
    return handleError(error);
  }
};
