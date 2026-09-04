import type { APIGatewayProxyEvent, APIGatewayProxyResult, Context } from 'aws-lambda';
import { dispatchService } from '../services/dispatchService.js';
import type { DispatchStatus } from '../domain/models.js';
import { ok, handleError } from '../utils/response.js';
import { logger } from '../utils/logger.js';
import { ValidationError } from '../domain/errors.js';

export const handler = async (
  event: APIGatewayProxyEvent,
  context: Context
): Promise<APIGatewayProxyResult> => {
  logger.addContext(context);
  const dispatchId = event.pathParameters?.dispatchId;
  const godownId = event.pathParameters?.godownId;

  try {
    if (dispatchId) {
      const dispatch = await dispatchService.getDispatch(dispatchId);
      return ok(dispatch);
    }

    if (godownId) {
      const status = event.queryStringParameters?.status as DispatchStatus | undefined;
      const limit = event.queryStringParameters?.limit
        ? parseInt(event.queryStringParameters.limit, 10)
        : 50;
      const dispatches = await dispatchService.listDispatches(godownId, status, limit);
      return ok(dispatches);
    }

    throw new ValidationError('Either dispatchId or godownId must be specified');
  } catch (error) {
    return handleError(error);
  }
};
