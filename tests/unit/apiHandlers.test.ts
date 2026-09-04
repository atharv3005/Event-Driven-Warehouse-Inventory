import { mockClient } from 'aws-sdk-client-mock';
import { DynamoDBDocumentClient, GetCommand, PutCommand, QueryCommand, TransactWriteCommand } from '@aws-sdk/lib-dynamodb';
import { SQSClient, SendMessageCommand } from '@aws-sdk/client-sqs';
import type { APIGatewayProxyEvent, Context } from 'aws-lambda';

import { handler as createGodownHandler } from '../../src/handlers/createGodown.js';
import { handler as getGodownHandler } from '../../src/handlers/getGodown.js';
import { handler as getCapacityHandler } from '../../src/handlers/getCapacity.js';
import { handler as getInventoryHandler } from '../../src/handlers/getInventory.js';
import { handler as getMovementsHandler } from '../../src/handlers/getMovements.js';
import { handler as createReceiptHandler } from '../../src/handlers/createReceipt.js';
import { handler as getReceiptHandler } from '../../src/handlers/getReceipt.js';
import { handler as createDispatchHandler } from '../../src/handlers/createDispatch.js';
import { handler as getDispatchHandler } from '../../src/handlers/getDispatch.js';
import { handler as healthHandler } from '../../src/handlers/health.js';

const dynamoMock = mockClient(DynamoDBDocumentClient);
const sqsMock = mockClient(SQSClient);

const mockContext: Context = {
  callbackWaitsForEmptyEventLoop: false,
  functionName: 'ApiFunction',
  functionVersion: '$LATEST',
  invokedFunctionArn: 'arn:aws:lambda:us-east-1:123456789012:function:ApiFunction',
  memoryLimitInMB: '512',
  awsRequestId: 'api-req-001',
  logGroupName: '/aws/lambda/ApiFunction',
  logStreamName: '2026/09/02/[$LATEST]mock',
  getRemainingTimeInMillis: () => 10000,
  done: () => {},
  fail: () => {},
  succeed: () => {},
};

function createMockEvent(overrides: Partial<APIGatewayProxyEvent> = {}): APIGatewayProxyEvent {
  return {
    body: null,
    headers: {},
    multiValueHeaders: {},
    httpMethod: 'GET',
    isBase64Encoded: false,
    path: '/',
    pathParameters: null,
    queryStringParameters: null,
    multiValueQueryStringParameters: null,
    stageVariables: null,
    requestContext: {
      accountId: '123456789012',
      apiId: 'api001',
      authorizer: {},
      protocol: 'HTTP/1.1',
      httpMethod: 'GET',
      identity: {
        accessKey: null,
        accountId: null,
        apiKey: null,
        apiKeyId: null,
        caller: null,
        clientCert: null,
        cognitoAuthenticationProvider: null,
        cognitoAuthenticationType: null,
        cognitoIdentityId: null,
        cognitoIdentityPoolId: null,
        principalOrgId: null,
        sourceIp: '127.0.0.1',
        user: null,
        userAgent: 'JestTest',
        userArn: null,
      },
      path: '/',
      stage: 'prod',
      requestId: 'req-001',
      requestTimeEpoch: 1600000000,
      resourceId: 'res-001',
      resourcePath: '/',
    },
    resource: '/',
    ...overrides,
  };
}

describe('API Gateway Handlers Unit Tests', () => {
  beforeEach(() => {
    dynamoMock.reset();
    sqsMock.reset();
    dynamoMock.on(GetCommand).resolves({ Item: undefined });
  });

  describe('Health Handler', () => {
    it('should return 200 HEALTHY', async () => {
      const event = createMockEvent({ path: '/health', httpMethod: 'GET' });
      const response = await healthHandler(event, mockContext);

      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data.status).toBe('HEALTHY');
    });
  });

  describe('Create Godown Handler', () => {
    it('should create godown and return 201', async () => {
      dynamoMock.on(PutCommand).resolves({});

      const event = createMockEvent({
        httpMethod: 'POST',
        body: JSON.stringify({
          name: 'Main Facility',
          location: 'Amritsar, Punjab',
          capacityKg: 500000,
        }),
      });

      const response = await createGodownHandler(event, mockContext);
      expect(response.statusCode).toBe(201);
      const body = JSON.parse(response.body);
      expect(body.data.name).toBe('Main Facility');
    });

    it('should return 400 on invalid payload', async () => {
      const event = createMockEvent({
        httpMethod: 'POST',
        body: JSON.stringify({
          name: '',
          location: '',
          capacityKg: -10,
        }),
      });

      const response = await createGodownHandler(event, mockContext);
      expect(response.statusCode).toBe(400);
    });
  });

  describe('Get Godown Handler', () => {
    it('should return godown details when godownId is provided', async () => {
      dynamoMock.on(GetCommand).resolves({
        Item: {
          PK: 'GODOWN#GDN-101',
          SK: 'METADATA',
          godownId: 'GDN-101',
          name: 'Central Godown',
          capacityKg: 100000,
          currentStockKg: 20000,
          availableCapacityKg: 80000,
        },
      });

      const event = createMockEvent({
        pathParameters: { godownId: 'GDN-101' },
      });

      const response = await getGodownHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data.godownId).toBe('GDN-101');
    });

    it('should return 404 when godown does not exist', async () => {
      dynamoMock.on(GetCommand).resolves({ Item: undefined });

      const event = createMockEvent({
        pathParameters: { godownId: 'GDN-NOT-FOUND' },
      });

      const response = await getGodownHandler(event, mockContext);
      expect(response.statusCode).toBe(404);
    });
  });

  describe('Get Capacity Handler', () => {
    it('should return capacity overview', async () => {
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'METADATA',
            godownId: 'GDN-101',
            name: 'Central Godown',
            capacityKg: 100000,
            currentStockKg: 40000,
            availableCapacityKg: 60000,
          },
        });

      dynamoMock.on(QueryCommand).resolves({
        Items: [
          {
            PK: 'GODOWN#GDN-101',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 40000,
          },
        ],
      });

      const event = createMockEvent({
        pathParameters: { godownId: 'GDN-101' },
      });

      const response = await getCapacityHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data.utilizationPercentage).toBe(40);
    });
  });

  describe('Get Inventory Handler', () => {
    it('should return inventory items list', async () => {
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'METADATA',
            godownId: 'GDN-101',
            capacityKg: 100000,
          },
        });

      dynamoMock.on(QueryCommand).resolves({
        Items: [
          {
            PK: 'GODOWN#GDN-101',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 30000,
          },
        ],
      });

      const event = createMockEvent({
        pathParameters: { godownId: 'GDN-101' },
      });

      const response = await getInventoryHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data).toHaveLength(1);
    });

    it('should return specific SKU inventory when commodity and variety are provided', async () => {
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'METADATA',
            godownId: 'GDN-101',
            capacityKg: 100000,
          },
        });

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'INVENTORY#WHEAT#SHARBATI' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            godownId: 'GDN-101',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            sku: 'WHEAT-SHARBATI',
            quantityKg: 30000,
          },
        });

      const event = createMockEvent({
        pathParameters: { godownId: 'GDN-101', commodity: 'WHEAT', variety: 'SHARBATI' },
      });

      const response = await getInventoryHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data.commodity).toBe('WHEAT');
      expect(body.data.variety).toBe('SHARBATI');
      expect(body.data.quantityKg).toBe(30000);
    });
  });

  describe('Get Movements Handler', () => {
    it('should return movements ledger with pagination', async () => {
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'METADATA',
            godownId: 'GDN-101',
          },
        });

      dynamoMock.on(QueryCommand).resolves({
        Items: [
          {
            PK: 'GODOWN#GDN-101',
            SK: 'MOVEMENT#2026-09-02T10:00:00Z#MOV-001',
            movementId: 'MOV-001',
            godownId: 'GDN-101',
            type: 'RECEIPT',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 20000,
            referenceId: 'RCP-001',
            timestamp: '2026-09-02T10:00:00Z',
          },
        ],
      });

      const event = createMockEvent({
        pathParameters: { godownId: 'GDN-101' },
        queryStringParameters: { limit: '10', type: 'RECEIPT' },
      });

      const response = await getMovementsHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data).toHaveLength(1);
    });
  });

  describe('Create Receipt Handler', () => {
    it('should process receipt and return 201', async () => {
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'IDEMPOTENCY#rcp-key-101', SK: 'RECORD' },
        })
        .resolves({ Item: undefined });

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'METADATA',
            godownId: 'GDN-101',
            capacityKg: 100000,
            currentStockKg: 10000,
            availableCapacityKg: 90000,
          },
        });

      dynamoMock.on(TransactWriteCommand).resolves({});

      const event = createMockEvent({
        httpMethod: 'POST',
        pathParameters: { godownId: 'GDN-101' },
        headers: { 'Idempotency-Key': 'rcp-key-101' },
        body: JSON.stringify({
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 20000,
          supplierId: 'SUP-01',
          vehicleNumber: 'PB-10-AZ-1111',
        }),
      });

      const response = await createReceiptHandler(event, mockContext);
      expect(response.statusCode).toBe(201);
      const body = JSON.parse(response.body);
      expect(body.data.receiptId).toMatch(/^RCP-/);
    });
  });

  describe('Get Receipt Handler', () => {
    it('should return receipt details', async () => {
      dynamoMock.on(GetCommand).resolves({
        Item: {
          PK: 'RECEIPT#RCP-101',
          SK: 'METADATA',
          receiptId: 'RCP-101',
          godownId: 'GDN-101',
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 20000,
          status: 'RECEIVED',
        },
      });

      const event = createMockEvent({
        pathParameters: { receiptId: 'RCP-101' },
      });

      const response = await getReceiptHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data.receiptId).toBe('RCP-101');
    });
  });

  describe('Create Dispatch Handler', () => {
    it('should process dispatch and return 202 with SQS job published', async () => {
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'IDEMPOTENCY#dsp-key-101', SK: 'RECORD' },
        })
        .resolves({ Item: undefined });

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'METADATA',
            godownId: 'GDN-101',
            capacityKg: 100000,
            currentStockKg: 50000,
            availableCapacityKg: 50000,
          },
        });

      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'INVENTORY#WHEAT#SHARBATI' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'INVENTORY#WHEAT#SHARBATI',
            godownId: 'GDN-101',
            commodity: 'WHEAT',
            variety: 'SHARBATI',
            quantityKg: 30000,
          },
        });

      dynamoMock.on(TransactWriteCommand).resolves({});
      sqsMock.on(SendMessageCommand).resolves({ MessageId: 'sqs-msg-1' });

      const event = createMockEvent({
        httpMethod: 'POST',
        pathParameters: { godownId: 'GDN-101' },
        headers: { 'Idempotency-Key': 'dsp-key-101' },
        body: JSON.stringify({
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 10000,
          buyerId: 'BUYER-01',
          vehicleNumber: 'HR-26-BQ-5555',
        }),
      });

      const response = await createDispatchHandler(event, mockContext);
      expect(response.statusCode).toBe(202);
      const body = JSON.parse(response.body);
      expect(body.data.dispatchId).toMatch(/^DSP-/);
      expect(body.data.status).toBe('PENDING');
    });
  });

  describe('Get Dispatch Handler', () => {
    it('should return dispatch by dispatchId', async () => {
      dynamoMock.on(GetCommand).resolves({
        Item: {
          PK: 'DISPATCH#DSP-101',
          SK: 'METADATA',
          dispatchId: 'DSP-101',
          godownId: 'GDN-101',
          commodity: 'WHEAT',
          variety: 'SHARBATI',
          quantityKg: 10000,
          status: 'PENDING',
        },
      });

      const event = createMockEvent({
        pathParameters: { dispatchId: 'DSP-101' },
      });

      const response = await getDispatchHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data.dispatchId).toBe('DSP-101');
    });

    it('should list dispatches by godownId', async () => {
      dynamoMock
        .on(GetCommand, {
          Key: { PK: 'GODOWN#GDN-101', SK: 'METADATA' },
        })
        .resolves({
          Item: {
            PK: 'GODOWN#GDN-101',
            SK: 'METADATA',
            godownId: 'GDN-101',
          },
        });

      dynamoMock.on(QueryCommand).resolves({
        Items: [
          {
            PK: 'DISPATCH#DSP-101',
            SK: 'METADATA',
            GSI1PK: 'GODOWN#GDN-101',
            GSI1SK: 'STATUS#PENDING#DATE#2026-09-02T10:00:00Z',
            dispatchId: 'DSP-101',
            godownId: 'GDN-101',
            status: 'PENDING',
          },
        ],
      });

      const event = createMockEvent({
        pathParameters: { godownId: 'GDN-101' },
      });

      const response = await getDispatchHandler(event, mockContext);
      expect(response.statusCode).toBe(200);
      const body = JSON.parse(response.body);
      expect(body.data).toHaveLength(1);
    });
  });
});
