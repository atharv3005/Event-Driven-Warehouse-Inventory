import type { APIGatewayProxyEvent, APIGatewayProxyResult, Context } from 'aws-lambda';
import { CreateDispatchSchema, validatePayload } from '../validation/schemas.js';
import { dispatchService } from '../services/dispatchService.js';
import { accepted, handleError } from '../utils/response.js';
import { logger } from '../utils/logger.js';
import { metrics } from '../utils/metrics.js';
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

    const idempotencyKey =
      event.headers?.['Idempotency-Key'] ||
      event.headers?.['idempotency-key'] ||
      event.headers?.['IDEMPOTENCY-KEY'];

    const rawBody = event.body ? JSON.parse(event.body) : {};
    const input = validatePayload(CreateDispatchSchema, rawBody);

    const { dispatch, idempotentReplay } = await dispatchService.createDispatch(
      godownId,
      input,
      idempotencyKey
    );

    const headers: Record<string, string> = {};
    if (idempotentReplay) {
      headers['X-Idempotent-Replay'] = 'true';
    }

    metrics.publishStoredMetrics();
    return accepted(dispatch, headers);
  } catch (error) {
    return handleError(error);
  }
};
