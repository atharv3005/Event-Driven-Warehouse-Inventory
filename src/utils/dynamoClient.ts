import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient } from '@aws-sdk/lib-dynamodb';

const region = process.env.AWS_REGION || process.env.AWS_DEFAULT_REGION || 'us-east-1';

export const TABLE_NAME = process.env.TABLE_NAME || 'GrainOS-InventoryTable';

export const rawDynamoClient = new DynamoDBClient({
  region,
});

export const dynamoDbClient = DynamoDBDocumentClient.from(rawDynamoClient, {
  marshallOptions: {
    convertEmptyValues: false,
    removeUndefinedValues: true,
    convertClassInstanceToMap: true,
  },
  unmarshallOptions: {
    wrapNumbers: false,
  },
});
