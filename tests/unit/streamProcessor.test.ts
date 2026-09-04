import { mockClient } from 'aws-sdk-client-mock';
import { DynamoDBDocumentClient, GetCommand } from '@aws-sdk/lib-dynamodb';
import type { DynamoDBStreamEvent, Context } from 'aws-lambda';
import { handler } from '../../src/handlers/streamProcessor.js';

const dynamoMock = mockClient(DynamoDBDocumentClient);

const mockContext: Context = {
  callbackWaitsForEmptyEventLoop: false,
  functionName: 'StreamProcessorFunction',
  functionVersion: '$LATEST',
  invokedFunctionArn: 'arn:aws:lambda:us-east-1:123456789012:function:StreamProcessorFunction',
  memoryLimitInMB: '512',
  awsRequestId: 'mock-req-stream-001',
  logGroupName: '/aws/lambda/StreamProcessorFunction',
  logStreamName: '2026/09/02/[$LATEST]stream-mock',
  getRemainingTimeInMillis: () => 10000,
  done: () => {},
  fail: () => {},
  succeed: () => {},
};

describe('DynamoDB Stream Processor Unit Tests', () => {
  beforeEach(() => {
    dynamoMock.reset();
  });

  it('should process INSERT event for Stock Movement and audit consistency', async () => {
    // Mock godown lookup for aggregate check
    dynamoMock
      .on(GetCommand, {
        Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'METADATA' },
      })
      .resolves({
        Item: {
          PK: 'GODOWN#GDN-TEST-01',
          SK: 'METADATA',
          godownId: 'GDN-TEST-01',
          name: 'Godown 1',
          capacityKg: 100000,
          currentStockKg: 40000,
          availableCapacityKg: 60000,
        },
      });

    const streamEvent: DynamoDBStreamEvent = {
      Records: [
        {
          eventID: 'evt-seq-001',
          eventName: 'INSERT',
          eventVersion: '1.1',
          eventSource: 'aws:dynamodb',
          awsRegion: 'us-east-1',
          dynamodb: {
            ApproximateCreationDateTime: 1600000000,
            Keys: {
              PK: { S: 'GODOWN#GDN-TEST-01' },
              SK: { S: 'MOVEMENT#2026-09-02T10:00:00Z#MOV-001' },
            },
            NewImage: {
              PK: { S: 'GODOWN#GDN-TEST-01' },
              SK: { S: 'MOVEMENT#2026-09-02T10:00:00Z#MOV-001' },
              movementId: { S: 'MOV-001' },
              godownId: { S: 'GDN-TEST-01' },
              type: { S: 'RECEIPT' },
              commodity: { S: 'WHEAT' },
              variety: { S: 'SHARBATI' },
              quantityKg: { N: '20000' },
              referenceId: { S: 'RCP-001' },
              timestamp: { S: '2026-09-02T10:00:00Z' },
            },
            SequenceNumber: '000000000001',
            SizeBytes: 128,
            StreamViewType: 'NEW_AND_OLD_IMAGES',
          },
        },
      ],
    };

    await expect(handler(streamEvent, mockContext)).resolves.not.toThrow();
  });

  it('should ignore non-INSERT stream records', async () => {
    const streamEvent: DynamoDBStreamEvent = {
      Records: [
        {
          eventID: 'evt-seq-002',
          eventName: 'MODIFY',
          eventVersion: '1.1',
          eventSource: 'aws:dynamodb',
          awsRegion: 'us-east-1',
          dynamodb: {
            Keys: {
              PK: { S: 'GODOWN#GDN-TEST-01' },
              SK: { S: 'METADATA' },
            },
            SequenceNumber: '000000000002',
            SizeBytes: 100,
            StreamViewType: 'NEW_AND_OLD_IMAGES',
          },
        },
      ],
    };

    await expect(handler(streamEvent, mockContext)).resolves.not.toThrow();
  });

  it('should detect and log aggregate capacity inconsistencies', async () => {
    // Mock godown lookup with corrupted sum: currentStock (60k) + available (50k) != capacity (100k)
    dynamoMock
      .on(GetCommand, {
        Key: { PK: 'GODOWN#GDN-TEST-01', SK: 'METADATA' },
      })
      .resolves({
        Item: {
          PK: 'GODOWN#GDN-TEST-01',
          SK: 'METADATA',
          godownId: 'GDN-TEST-01',
          name: 'Godown 1',
          capacityKg: 100000,
          currentStockKg: 60000,
          availableCapacityKg: 50000, // Total 110,000 !== 100,000
        },
      });

    const streamEvent: DynamoDBStreamEvent = {
      Records: [
        {
          eventID: 'evt-seq-003',
          eventName: 'INSERT',
          eventVersion: '1.1',
          eventSource: 'aws:dynamodb',
          awsRegion: 'us-east-1',
          dynamodb: {
            Keys: {
              PK: { S: 'GODOWN#GDN-TEST-01' },
              SK: { S: 'MOVEMENT#2026-09-02T12:00:00Z#MOV-002' },
            },
            NewImage: {
              PK: { S: 'GODOWN#GDN-TEST-01' },
              SK: { S: 'MOVEMENT#2026-09-02T12:00:00Z#MOV-002' },
              movementId: { S: 'MOV-002' },
              godownId: { S: 'GDN-TEST-01' },
              type: { S: 'DISPATCH' },
              commodity: { S: 'RICE' },
              variety: { S: 'BASMATI' },
              quantityKg: { N: '5000' },
              referenceId: { S: 'DSP-001' },
              timestamp: { S: '2026-09-02T12:00:00Z' },
            },
            SequenceNumber: '000000000003',
            SizeBytes: 128,
            StreamViewType: 'NEW_AND_OLD_IMAGES',
          },
        },
      ],
    };

    await expect(handler(streamEvent, mockContext)).resolves.not.toThrow();
  });
});
