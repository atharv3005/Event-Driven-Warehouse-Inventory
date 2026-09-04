import { GetCommand, QueryCommand, UpdateCommand } from '@aws-sdk/lib-dynamodb';
import type { Dispatch, DispatchStatus } from '../domain/models.js';
import { DispatchNotFoundError } from '../domain/errors.js';
import { dynamoDbClient, TABLE_NAME } from '../utils/dynamoClient.js';
import { logger } from '../utils/logger.js';

export class DispatchRepository {
  /**
   * Retrieves a dispatch record by ID
   */
  async getDispatchById(dispatchId: string): Promise<Dispatch | null> {
    const result = await dynamoDbClient.send(
      new GetCommand({
        TableName: TABLE_NAME,
        Key: {
          PK: `DISPATCH#${dispatchId}`,
          SK: 'METADATA',
        },
      })
    );

    if (!result || !result.Item) {
      return null;
    }

    const { PK: _pk, SK: _sk, GSI1PK: _gsi1pk, GSI1SK: _gsi1sk, ...dispatch } = result.Item;
    return dispatch as Dispatch;
  }

  /**
   * Updates dispatch processing status and timestamp
   */
  async updateDispatchStatus(
    dispatchId: string,
    status: DispatchStatus,
    processedAt?: string,
    failureReason?: string
  ): Promise<Dispatch> {
    const existing = await this.getDispatchById(dispatchId);
    if (!existing) {
      throw new DispatchNotFoundError(dispatchId);
    }

    const newGsi1Sk = `STATUS#${status}#DATE#${existing.createdAt}`;
    const now = processedAt || new Date().toISOString();

    let updateExpression = 'SET #status = :status, GSI1SK = :gsi1sk, processedAt = :processedAt';
    const expressionAttributeNames: Record<string, string> = {
      '#status': 'status',
    };
    const expressionAttributeValues: Record<string, unknown> = {
      ':status': status,
      ':gsi1sk': newGsi1Sk,
      ':processedAt': now,
    };

    if (failureReason) {
      updateExpression += ', failureReason = :failureReason';
      expressionAttributeValues[':failureReason'] = failureReason;
    }

    logger.debug('Updating dispatch status in DynamoDB', { dispatchId, status, newGsi1Sk });

    const result = await dynamoDbClient.send(
      new UpdateCommand({
        TableName: TABLE_NAME,
        Key: {
          PK: `DISPATCH#${dispatchId}`,
          SK: 'METADATA',
        },
        UpdateExpression: updateExpression,
        ExpressionAttributeNames: expressionAttributeNames,
        ExpressionAttributeValues: expressionAttributeValues,
        ReturnValues: 'ALL_NEW',
      })
    );

    const { PK: _pk, SK: _sk, GSI1PK: _gsi1pk, GSI1SK: _gsi1sk, ...updated } = result?.Attributes || {};
    return updated as Dispatch;
  }

  /**
   * Lists dispatches by godown and optional status using GSI1
   */
  async listDispatchesByGodownAndStatus(
    godownId: string,
    status?: DispatchStatus,
    limit: number = 50
  ): Promise<Dispatch[]> {
    let keyCondition = 'GSI1PK = :gsi1pk';
    const expressionAttributeValues: Record<string, unknown> = {
      ':gsi1pk': `GODOWN#${godownId}`,
    };

    if (status) {
      keyCondition += ' AND begins_with(GSI1SK, :statusPrefix)';
      expressionAttributeValues[':statusPrefix'] = `STATUS#${status}`;
    }

    const result = await dynamoDbClient.send(
      new QueryCommand({
        TableName: TABLE_NAME,
        IndexName: 'GSI1',
        KeyConditionExpression: keyCondition,
        ExpressionAttributeValues: expressionAttributeValues,
        ScanIndexForward: false,
        Limit: limit,
      })
    );

    if (!result || !result.Items) {
      return [];
    }

    return result.Items.map((item) => {
      const { PK: _pk, SK: _sk, GSI1PK: _gsi1pk, GSI1SK: _gsi1sk, ...dispatch } = item;
      return dispatch as Dispatch;
    });
  }
}

export const dispatchRepository = new DispatchRepository();
