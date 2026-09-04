import { GetCommand, PutCommand } from '@aws-sdk/lib-dynamodb';
import type { IdempotencyRecord } from '../domain/models.js';
import { dynamoDbClient, TABLE_NAME } from '../utils/dynamoClient.js';
import { logger } from '../utils/logger.js';

export class IdempotencyRepository {
  /**
   * Retrieves an idempotency lock record by key
   */
  async getIdempotencyRecord(key: string): Promise<IdempotencyRecord | null> {
    const result = await dynamoDbClient.send(
      new GetCommand({
        TableName: TABLE_NAME,
        Key: {
          PK: `IDEMPOTENCY#${key}`,
          SK: 'RECORD',
        },
      })
    );

    if (!result || !result.Item) {
      return null;
    }

    const { PK: _pk, SK: _sk, ...record } = result.Item;
    return record as IdempotencyRecord;
  }

  /**
   * Saves an idempotency response record with TTL (defaults to 24 hours)
   */
  async saveIdempotencyRecord(record: IdempotencyRecord): Promise<void> {
    logger.debug('Saving idempotency record', { key: record.idempotencyKey });

    await dynamoDbClient.send(
      new PutCommand({
        TableName: TABLE_NAME,
        Item: {
          PK: `IDEMPOTENCY#${record.idempotencyKey}`,
          SK: 'RECORD',
          ...record,
        },
      })
    );
  }
}

export const idempotencyRepository = new IdempotencyRepository();
