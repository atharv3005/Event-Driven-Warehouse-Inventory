import { SQSClient } from '@aws-sdk/client-sqs';

const region = process.env.AWS_REGION || process.env.AWS_DEFAULT_REGION || 'us-east-1';

export const DISPATCH_QUEUE_URL = process.env.DISPATCH_QUEUE_URL || '';

export const sqsClient = new SQSClient({
  region,
});
