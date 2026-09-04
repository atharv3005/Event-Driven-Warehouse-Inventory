import { GetCommand, PutCommand, ScanCommand } from '@aws-sdk/lib-dynamodb';
import type { Godown } from '../domain/models.js';
import { dynamoDbClient, TABLE_NAME } from '../utils/dynamoClient.js';
import { logger } from '../utils/logger.js';

export class GodownRepository {
  /**
   * Persists a new Godown entity
   */
  async createGodown(godown: Godown): Promise<Godown> {
    const item = {
      PK: `GODOWN#${godown.godownId}`,
      SK: 'METADATA',
      ...godown,
    };

    logger.debug('Creating godown record', { godownId: godown.godownId });

    await dynamoDbClient.send(
      new PutCommand({
        TableName: TABLE_NAME,
        Item: item,
        ConditionExpression: 'attribute_not_exists(PK) AND attribute_not_exists(SK)',
      })
    );

    return godown;
  }

  /**
   * Retrieves Godown by godownId
   */
  async getGodownById(godownId: string): Promise<Godown | null> {
    const result = await dynamoDbClient.send(
      new GetCommand({
        TableName: TABLE_NAME,
        Key: {
          PK: `GODOWN#${godownId}`,
          SK: 'METADATA',
        },
      })
    );

    if (!result || !result.Item) {
      return null;
    }

    const { PK: _pk, SK: _sk, ...godown } = result.Item;
    return godown as Godown;
  }

  /**
   * Lists all godowns (for administrative scanning)
   */
  async listGodowns(): Promise<Godown[]> {
    const result = await dynamoDbClient.send(
      new ScanCommand({
        TableName: TABLE_NAME,
        FilterExpression: 'SK = :sk AND begins_with(PK, :pkPrefix)',
        ExpressionAttributeValues: {
          ':sk': 'METADATA',
          ':pkPrefix': 'GODOWN#',
        },
      })
    );

    if (!result || !result.Items) {
      return [];
    }

    return result.Items.map((item) => {
      const { PK: _pk, SK: _sk, ...godown } = item;
      return godown as Godown;
    });
  }
}

export const godownRepository = new GodownRepository();
