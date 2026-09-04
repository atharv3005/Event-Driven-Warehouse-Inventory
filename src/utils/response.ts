import type { APIGatewayProxyResult } from 'aws-lambda';
import { DomainError } from '../domain/errors.js';
import { logger } from './logger.js';

const CORS_HEADERS: Record<string, string> = {
  'Content-Type': 'application/json',
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization, X-Requested-With, Idempotency-Key, idempotency-key',
};

export function buildResponse(
  statusCode: number,
  body: unknown,
  additionalHeaders: Record<string, string> = {}
): APIGatewayProxyResult {
  return {
    statusCode,
    headers: {
      ...CORS_HEADERS,
      ...additionalHeaders,
    },
    body: typeof body === 'string' ? body : JSON.stringify(body),
  };
}

export function ok(data: unknown, headers?: Record<string, string>): APIGatewayProxyResult {
  return buildResponse(200, { success: true, data }, headers);
}

export function created(data: unknown, headers?: Record<string, string>): APIGatewayProxyResult {
  return buildResponse(201, { success: true, data }, headers);
}

export function accepted(data: unknown, headers?: Record<string, string>): APIGatewayProxyResult {
  return buildResponse(202, { success: true, data }, headers);
}

export function noContent(headers?: Record<string, string>): APIGatewayProxyResult {
  return buildResponse(204, '', headers);
}

export function handleError(error: unknown): APIGatewayProxyResult {
  if (error instanceof DomainError) {
    logger.warn('Domain error occurred', {
      errorCode: error.errorCode,
      statusCode: error.statusCode,
      message: error.message,
    });

    return buildResponse(error.statusCode, {
      success: false,
      error: {
        code: error.errorCode,
        message: error.message,
      },
    });
  }

  // AWS or unexpected error
  logger.error('Unhandled internal error', { error });

  return buildResponse(500, {
    success: false,
    error: {
      code: 'INTERNAL_SERVER_ERROR',
      message: 'An unexpected internal error occurred. Please try again later.',
    },
  });
}
