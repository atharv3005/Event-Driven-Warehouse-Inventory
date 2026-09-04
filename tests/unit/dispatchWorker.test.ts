import { mockClient } from 'aws-sdk-client-mock';
import { DynamoDBDocumentClient, GetCommand, UpdateCommand } from '@aws-sdk/lib-dynamodb';
import type { SQSEvent, Context } from 'aws-lambda';
import { handler } from '../../src/handlers/dispatchWorker.js';

const dynamoMock = mockClient(DynamoDBDocumentClient);

const mockContext: Context = {
  callbackWaitsForEmptyEventLoop: false,
  functionName: 'DispatchWorkerFunction',
  functionVersion: '$LATEST',
  invokedFunctionArn: 'arn:aws:lambda:us-east-1:123456789012:function:DispatchWorkerFunction',
  memoryLimitInMB: '512',
  awsRequestId: 'mock-req-001',
  logGroupName: '/aws/lambda/DispatchWorkerFunction',
  logStreamName: '2026/09/02/[$LATEST]mock',
  getRemainingTimeInMillis: () => 10000,
  done: () => {},
  fail: () => {},
  succeed: () => {},
};

describe('Dispatch Worker SQS Handler Unit Tests', () => {
  beforeEach(() => {
    dynamoMock.reset();
  });

  it('should successfully process valid SQS dispatch messages and mark them PROCESSED', async () => {
    const jobPayload = {
      dispatchId: 'DSP-TEST-001',
      godownId: 'GDN-TEST-01',
      commodity: 'WHEAT',
      variety: 'SHARBATI',
      quantityKg: 10000,
      buyerId: 'BUYER-001',
      vehicleNumber: 'PB-10-AZ-1111',
      timestamp: new Date().toISOString(),
    };

    // 1. Mock existing dispatch lookup
    dynamoMock
      .on(GetCommand, {
        Key: { PK: 'DISPATCH#DSP-TEST-001', SK: 'METADATA' },
      })
      .resolves({
        Item: {
          PK: 'DISPATCH#DSP-TEST-001',
          SK: 'METADATA',
          dispatchId: 'DSP-TEST-001',
          godownId: 'GDN-TEST-01',
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 10000,
          buyerId: 'BUYER-001',
          vehicleNumber: 'PB-10-AZ-1111',
          status: 'PENDING',
          createdAt: new Date().toISOString(),
        },
      });

    // 2. Mock status update
    dynamoMock.on(UpdateCommand).resolves({
      Attributes: {
        dispatchId: 'DSP-TEST-001',
        status: 'PROCESSED',
      },
    });

    const event: SQSEvent = {
      Records: [
        {
          messageId: 'msg-001',
          receiptHandle: 'rh-001',
          body: JSON.stringify(jobPayload),
          attributes: {
            ApproximateReceiveCount: '1',
            SentTimestamp: '1600000000000',
            SenderId: 'sender-01',
            ApproximateFirstReceiveTimestamp: '1600000000001',
          },
          messageAttributes: {},
          md5OfBody: 'md5-001',
          eventSource: 'aws:sqs',
          eventSourceARN: 'arn:aws:sqs:us-east-1:123456789012:GrainOS-DispatchQueue',
          awsRegion: 'us-east-1',
        },
      ],
    };

    const response = await handler(event, mockContext);

    expect(response.batchItemFailures).toHaveLength(0);
  });

  it('should capture batch item failures for poison pills / malformed messages', async () => {
    const event: SQSEvent = {
      Records: [
        {
          messageId: 'malformed-msg-001',
          receiptHandle: 'rh-002',
          body: 'INVALID JSON STRING {{{',
          attributes: {
            ApproximateReceiveCount: '1',
            SentTimestamp: '1600000000000',
            SenderId: 'sender-01',
            ApproximateFirstReceiveTimestamp: '1600000000001',
          },
          messageAttributes: {},
          md5OfBody: 'md5-002',
          eventSource: 'aws:sqs',
          eventSourceARN: 'arn:aws:sqs:us-east-1:123456789012:GrainOS-DispatchQueue',
          awsRegion: 'us-east-1',
        },
      ],
    };

    const response = await handler(event, mockContext);

    expect(response.batchItemFailures).toHaveLength(1);
    expect(response.batchItemFailures[0]?.itemIdentifier).toBe('malformed-msg-001');
  });
});
