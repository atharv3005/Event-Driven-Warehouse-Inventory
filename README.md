# Event-Driven Warehouse Inventory Backend

[![GrainOS CI/CD](https://github.com/atharv3005/Event-Driven-Warehouse-Inventory/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/atharv3005/Event-Driven-Warehouse-Inventory/actions/workflows/ci-cd.yml)
[![Node.js](https://img.shields.io/badge/Node.js-22.x-green.svg)](https://nodejs.org/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.x-blue.svg)](https://www.typescriptlang.org/)
[![AWS SAM](https://img.shields.io/badge/AWS-SAM-orange.svg)](https://aws.amazon.com/serverless/sam/)
[![DynamoDB](https://img.shields.io/badge/DynamoDB-Single--Table-purple.svg)](https://aws.amazon.com/dynamodb/)
[![Jest Tests](https://img.shields.io/badge/Tests-53%20Passed-brightgreen.svg)](https://jestjs.io/)

Production-grade, serverless, event-driven warehouse inventory and dispatch tracking backend built with **AWS Lambda**, **Amazon DynamoDB**, **Amazon API Gateway**, **Amazon SQS**, and **Amazon CloudWatch**, provisioned via **AWS SAM (Serverless Application Model)**.

Designed for high-throughput warehouse logistics and agricultural storage facilities (godowns), the system models multi-commodity stock movements, real-time godown capacity tracking, and dispatch slips using single-table DynamoDB access patterns, DynamoDB Streams projection processing, and asynchronous SQS message decoupling with Dead-Letter Queue (DLQ) resiliency.

---

## Architecture & System Design

```mermaid
flowchart TD
    Client(["HTTP Client / ERP System"])

    subgraph APILayer["1. API Gateway Layer"]
        APIGW["Amazon API Gateway (REST API /prod)"]
    end

    subgraph ComputeLayer["2. Serverless Compute (AWS Lambda)"]
        CreateReceiptLambda["createReceipt Lambda\n(Inward Stock Transaction)"]
        CreateDispatchLambda["createDispatch Lambda\n(Outward Dispatch Transaction)"]
        QueryLambdas["Query Lambdas\n(Godowns, Capacity, Inventory, Movements)"]
        DispatchWorkerLambda["dispatchWorker Lambda\n(Async Fulfillment & ERP Sync)"]
        StreamProcessorLambda["streamProcessor Lambda\n(Stream Projections & EMF Audit)"]
    end

    subgraph StorageLayer["3. Database (Amazon DynamoDB)"]
        DynamoDB[("DynamoDB: InventoryTable\n(Single-Table, GSI1, Streams, TTL)")]
    end

    subgraph AsyncLayer["4. Asynchronous Decoupling (Amazon SQS)"]
        DispatchQueue["SQS: DispatchQueue\n(VisibilityTimeout: 30s)"]
        DispatchDLQ["SQS: DispatchDLQ\n(MaxReceiveCount: 3)"]
    end

    subgraph ObservabilityLayer["5. Observability & Alarms (CloudWatch)"]
        CWAlarms["CloudWatch Alarms\n- LambdaErrorsAlarm\n- DynamoDBReadThrottleAlarm\n- DynamoDBWriteThrottleAlarm\n- DispatchDLQAlarm"]
        CWMetrics["CloudWatch EMF Metrics\n(Stock Events, Utilization %, Inconsistencies)"]
    end

    Client -->|"HTTP POST / GET"| APIGW
    APIGW -->|"POST /godowns/:id/receipts"| CreateReceiptLambda
    APIGW -->|"POST /godowns/:id/dispatches"| CreateDispatchLambda
    APIGW -->|"GET /godowns, /capacity, /inventory"| QueryLambdas

    CreateReceiptLambda -->|"Atomic TransactWriteItems"| DynamoDB
    CreateDispatchLambda -->|"Atomic TransactWriteItems"| DynamoDB
    CreateDispatchLambda -->|"Enqueue Dispatch Job"| DispatchQueue
    QueryLambdas -->|"GetItem / Query GSI1"| DynamoDB

    DispatchQueue -->|"Batch Event Source Mapping"| DispatchWorkerLambda
    DispatchQueue -.->|"Dead-Letter after 3 retries"| DispatchDLQ
    DispatchWorkerLambda -->|"Update Status to PROCESSED"| DynamoDB

    DynamoDB -->|"DynamoDB Streams: INSERT Movement"| StreamProcessorLambda
    StreamProcessorLambda -->|"Emit EMF Metrics & Audit Capacity"| CWMetrics

    ComputeLayer -.->|"Report Errors"| CWAlarms
    DynamoDB -.->|"Report Throttling"| CWAlarms
    DispatchDLQ -.->|"Alert on Poison Pills"| CWAlarms
```

### Core Architecture Highlights
- **Strict Atomicity via `TransactWriteItems`**: Inward receipts and outward dispatches update Godown stock capacity, write receipt/dispatch records, record stock movements in the ledger, upsert commodity inventory balances, and persist idempotency locks in a single atomic transaction.
- **Over-Capacity & Negative Inventory Prevention**: DynamoDB conditional expressions (`availableCapacityKg >= :qty`, `quantityKg >= :dispatchQty`) guarantee that inventory never drops below zero and godown capacity is never exceeded, even under extreme concurrent requests.
- **Guaranteed API Idempotency**: Header-driven (`Idempotency-Key`) lock records with DynamoDB TTL (24 hours) prevent duplicate processing of financial and inventory transactions. Replayed requests return cached responses with `X-Idempotent-Replay: true`.
- **Decoupled Asynchronous Processing via SQS & DLQ**: Outward dispatches return HTTP 202 Accepted immediately, enqueuing downstream fulfillment jobs to Amazon SQS (`DispatchQueue`). An async worker processes jobs, interacts with external weighbridges and ERPs, updates dispatch status to `PROCESSED`, and routes failed records to `DispatchDLQ` after 3 retries.
- **DynamoDB Streams & CloudWatch EMF Metrics**: Real-time projections audit capacity aggregate consistency (`currentStockKg + availableCapacityKg == capacityKg`) and emit custom CloudWatch Embedded Metric Format (EMF) metrics.
- **CloudWatch Monitoring & Alarms**: Infrastructure includes automated alarms for Lambda invocation errors, DynamoDB read/write throttling events, and SQS DLQ messages.

---

## DynamoDB Single-Table Schema

**Table Name**: `GrainOS-InventoryTable`  
**Primary Key**: `PK` (String, Hash) | `SK` (String, Range)  
**Global Secondary Index (GSI1)**: `GSI1PK` (String, Hash) | `GSI1SK` (String, Range)  
**Stream**: `NEW_AND_OLD_IMAGES` | **TTL Attribute**: `ttl`

### Entity Data Model

| Entity | PK | SK | GSI1PK | GSI1SK | Attributes |
|---|---|---|---|---|---|
| **Godown Metadata** | `GODOWN#<godownId>` | `METADATA` | - | - | `godownId`, `name`, `location`, `capacityKg`, `currentStockKg`, `availableCapacityKg`, `createdAt`, `updatedAt` |
| **Commodity Inventory (SKU)** | `GODOWN#<godownId>` | `INVENTORY#<commodity>#<variety>` | - | - | `godownId`, `commodity`, `variety`, `sku`, `quantityKg`, `reservedQuantityKg`, `updatedAt` |
| **Stock Movement Ledger** | `GODOWN#<godownId>` | `MOVEMENT#<timestamp>#<movementId>` | - | - | `movementId`, `godownId`, `type` (`RECEIPT` / `GOODS_RECEIPT` / `DISPATCH`), `commodity`, `variety`, `sku`, `quantityKg`, `resultingStockKg`, `referenceId`, `timestamp` |
| **Receipt Record** | `RECEIPT#<receiptId>` | `METADATA` | - | - | `receiptId`, `godownId`, `commodity`, `variety`, `sku`, `quantityKg`, `supplierId`, `vehicleNumber`, `receivedAt`, `status` |
| **Dispatch Record** | `DISPATCH#<dispatchId>` | `METADATA` | `GODOWN#<godownId>` | `STATUS#<status>#DATE#<createdAt>` | `dispatchId`, `godownId`, `commodity`, `variety`, `sku`, `quantityKg`, `buyerId`, `vehicleNumber`, `status` (`PENDING`/`PROCESSED`/`FAILED`), `createdAt`, `processedAt` |
| **Idempotency Lock** | `IDEMPOTENCY#<key>` | `RECORD` | - | - | `idempotencyKey`, `responseCode`, `responseBody`, `createdAt`, `ttl` (Unix Timestamp) |

### Single-Table Access Patterns

| Access Pattern | Method | Key Condition & Expression | Target |
|---|---|---|---|
| Get Godown by ID | `GetItem` | `PK = GODOWN#<godownId>`, `SK = METADATA` | Table |
| List All Godowns | `Scan` | Filter `SK = METADATA` and `begins_with(PK, GODOWN#)` | Table |
| Get SKU Inventory in Godown | `GetItem` | `PK = GODOWN#<godownId>`, `SK = INVENTORY#<COMMODITY>#<VARIETY>` | Table |
| List All Inventory in Godown | `Query` | `PK = GODOWN#<godownId>`, `begins_with(SK, INVENTORY#)` | Table |
| Get Movement History (Chronological) | `Query` | `PK = GODOWN#<godownId>`, `SK BETWEEN MOVEMENT#<start> AND MOVEMENT#<end>` (ScanIndexForward: false) | Table |
| Get Receipt by ID | `GetItem` | `PK = RECEIPT#<receiptId>`, `SK = METADATA` | Table |
| Get Dispatch by ID | `GetItem` | `PK = DISPATCH#<dispatchId>`, `SK = METADATA` | Table |
| List Dispatches by Godown & Status | `Query` | `GSI1PK = GODOWN#<godownId>`, `begins_with(GSI1SK, STATUS#<status>)` | GSI1 |
| Execute Inward Receipt | `TransactWriteItems` | 4 operations: Update Godown Capacity, Put Receipt, Put Movement, Upsert Inventory | Table |
| Execute Outward Dispatch | `TransactWriteItems` | 4 operations: Decrement Inventory, Decrement Stock / Add Capacity, Put Dispatch, Put Movement | Table |

---

## Event Flows

### 1. Inward Goods Receipt Flow
1. Client sends `POST /godowns/{godownId}/receipts` with weighbridge payload (`commodity`, `variety`, `grossWeightKg`, `tareWeightKg`, `supplierId`, `vehicleNumber`). Client-supplied `netWeightKg` or `quantityKg` is rejected (`400`).
2. Server validates `grossWeightKg > 0`, `tareWeightKg >= 0`, `tareWeightKg < grossWeightKg`, trims/uppercases `vehicleNumber`, and computes `netWeightKg = grossWeightKg - tareWeightKg` using exact `Decimal` arithmetic.
3. `createReceipt` checks idempotency cache in DynamoDB and pre-validates godown capacity (`availableCapacityKg >= netWeightKg`).
4. Executes atomic `TransactWriteItems` across 4 items using `netWeightKg`:
   - **Godown**: `currentStockKg += netWeightKg`, `availableCapacityKg -= netWeightKg` (Condition: `availableCapacityKg >= netWeightKg`).
   - **Receipt**: Writes `RECEIPT#<id>` record storing `grossWeightKg`, `tareWeightKg`, `netWeightKg`, and `quantityKg`.
   - **Movement Ledger**: Writes `MOVEMENT#<timestamp>#<id>` (`RECEIPT`).
   - **Inventory**: Atomic upsert `INVENTORY#<commodity>#<variety>` (`quantityKg += netWeightKg`).
   - *(Optional)* Writes `IDEMPOTENCY#<key>` lock record.
5. Returns `201 Created` with receipt and weight details.

### 2. Outward Dispatch Flow
1. Client sends `POST /godowns/{godownId}/dispatches` with dispatch details.
2. `createDispatch` pre-validates that available commodity stock is sufficient.
3. Executes atomic `TransactWriteItems`:
   - **Inventory**: `quantityKg -= qty` (Condition: `quantityKg >= qty`).
   - **Godown**: `currentStockKg -= qty`, `availableCapacityKg += qty` (Condition: `currentStockKg >= qty`).
   - **Dispatch**: Writes `DISPATCH#<id>` in `PENDING` state with GSI1 status index.
   - **Movement Ledger**: Writes `MOVEMENT#<timestamp>#<id>` (`DISPATCH`).
4. Enqueues dispatch message to Amazon SQS (`DispatchQueue`).
5. Returns `202 Accepted` immediately to client.

### 3. Asynchronous SQS Worker Flow
1. Amazon SQS triggers `dispatchWorker` with batches up to 10 messages.
2. Worker deserializes and validates message payload with Zod schema.
3. Interacts with external ERP / weighbridge hardware systems (simulated deterministic latency).
4. Updates dispatch item status in DynamoDB to `PROCESSED` with `processedAt` timestamp and updates GSI1 sort key.
5. Partial batch failures return `batchItemFailures` so SQS retries only failed messages.
6. Messages exceeding `maxReceiveCount: 3` are automatically moved to `DispatchDLQ`.

### 4. DynamoDB Streams Outbox & Projection Flow
1. DynamoDB Stream captures `INSERT` events on `DISPATCH#` and `MOVEMENT#` records with `ReportBatchItemFailures`, `BisectBatchOnFunctionError: true`, `MaximumRetryAttempts: 3`, and an `OnFailure` SQS destination (`StreamDLQ`).
2. For `DISPATCH#` (`status: PENDING`), `stream_processor` publishes the dispatch job to `DispatchQueue` (Transactional Outbox pattern). If SQS fails, only that record's `SequenceNumber` is returned in `batchItemFailures` for retry; after 3 failed attempts, the stream failure metadata is sent to `StreamDLQ`.
3. For `MOVEMENT#`, `stream_processor` atomically claims `STREAM_EVENT#<eventID>` in DynamoDB (`ConditionExpression: attribute_not_exists(PK)`) so retries never double-count CloudWatch EMF metrics (`StockMovementEvents`, `StreamInwardReceivedKg`, `StreamOutwardDispatchedKg`).
4. Queries godown record to verify aggregate consistency:
   $$\text{currentStockKg} + \text{availableCapacityKg} = \text{capacityKg}$$
5. If aggregate sum matches total capacity, emits `GodownUtilizationPct` metric; if inconsistency detected, logs critical alert and emits `CapacityInconsistencyDetected`.

### 5. Failed Dispatch Recovery (`StreamDLQ` & `DispatchDLQ`)
- **If an event lands in `StreamDLQ` (DynamoDB Stream `OnFailure` destination)**:
  - **Important**: AWS Lambda's DynamoDB Stream `OnFailure` destination writes **stream position metadata** (`DDBStreamBatchInfo` containing `shardId`, `startSequenceNumber`, `endSequenceNumber`, `streamArn`), **not the full DynamoDB item**.
  - **How to recover**:
    1. Read the `StreamDLQ` message to identify the affected `shardId` and sequence number window (or query `InventoryTable` `GSI1` for `STATUS#PENDING` dispatches).
    2. Retrieve the original item from DynamoDB (or read the stream record via `dynamodb:GetShardIterator` + `GetRecords` within DynamoDB Streams' 24-hour retention window).
    3. Fix the underlying issue (for example, queue permissions or SQS availability) and re-enqueue the `DispatchJobMessage` JSON to `DispatchQueue` (or update the dispatch status after manual fulfillment).
- **If a message lands in `DispatchDLQ` (SQS worker failure after 3 retries)**:
  - `DispatchDLQ` contains the full `DispatchJobMessage` JSON payload. After resolving the downstream error, redrive the message from `DispatchDLQ` back to `DispatchQueue`. `dispatch_worker` enforces idempotency with a DynamoDB condition (`#status = PENDING`) so duplicate deliveries are safely ignored.

---

## API Endpoints Specification

### Godown Management
- `POST /godowns`: Register new warehouse storage facility.
- `GET /godowns`: List all registered godowns.
- `GET /godowns/{godownId}`: Retrieve godown details.
- `GET /godowns/{godownId}/capacity`: Get real-time capacity overview, utilization %, and commodity breakdown.
- `GET /godowns/{godownId}/inventory`: List all commodity stocks in godown.
- `GET /godowns/{godownId}/inventory/{commodity}/{variety}`: Get inventory for a specific SKU.
- `GET /godowns/{godownId}/movements`: Query movement ledger with filters (`limit`, `type`, `startTime`, `endTime`).

### Inward Receipts (Goods Receipt)
- `POST /godowns/{godownId}/receipts`: Record inward grain weighbridge receipt (`netWeightKg` is computed server-side from `grossWeightKg - tareWeightKg`; client-supplied `netWeightKg` or `quantityKg` is rejected with `400`).
  - **Headers**: `Idempotency-Key` (optional, string)
  - **Request Body**:
    ```json
    {
      "commodity": "WHEAT",
      "variety": "SHARBATI",
      "grossWeightKg": 62500,
      "tareWeightKg": 12500,
      "supplierId": "SUP-PUNJAB-99",
      "vehicleNumber": "PB-10-AZ-1234"
    }
    ```
  - **Response (201 Created)**:
    ```json
    {
      "success": true,
      "data": {
        "receiptId": "RCP-A1B2C3D4",
        "godownId": "GDN-101",
        "commodity": "WHEAT",
        "variety": "SHARBATI",
        "sku": "WHEAT-SHARBATI",
        "grossWeightKg": 62500,
        "tareWeightKg": 12500,
        "netWeightKg": 50000,
        "quantityKg": 50000,
        "supplierId": "SUP-PUNJAB-99",
        "vehicleNumber": "PB-10-AZ-1234",
        "receivedAt": "2026-09-04T10:00:00.000Z",
        "status": "RECEIVED"
      }
    }
    ```
- `GET /receipts/{receiptId}`: Retrieve receipt by ID.

### Outward Dispatches (Dispatch Slips)
- `POST /godowns/{godownId}/dispatches`: Create outward dispatch slip.
  - **Headers**: `Idempotency-Key` (optional, string)
  - **Request Body**:
    ```json
    {
      "commodity": "WHEAT",
      "variety": "SHARBATI",
      "quantityKg": 20000,
      "buyerId": "BUYER-ROLLER-FLOUR-MILLS",
      "vehicleNumber": "HR-26-BQ-5678"
    }
    ```
  - **Response (202 Accepted)**:
    ```json
    {
      "success": true,
      "data": {
        "dispatchId": "DSP-E5F6G7H8",
        "godownId": "GDN-101",
        "commodity": "WHEAT",
        "variety": "SHARBATI",
        "sku": "WHEAT-SHARBATI",
        "quantityKg": 20000,
        "buyerId": "BUYER-ROLLER-FLOUR-MILLS",
        "vehicleNumber": "HR-26-BQ-5678",
        "status": "PENDING",
        "createdAt": "2026-09-04T10:05:00.000Z"
      }
    }
    ```
- `GET /dispatches/{dispatchId}`: Get dispatch slip details and status (`PENDING` / `PROCESSED`).
- `GET /godowns/{godownId}/dispatches?status=PENDING`: Query dispatches by godown and status via GSI1.

### Health Check
- `GET /health`: Returns service health and uptime status.

---

## AWS SAM Infrastructure as Code

The entire serverless stack is defined in [`template.yaml`](template.yaml) using AWS SAM:

### Resources Provisioned
1. **API Gateway (`AWS::Serverless::Api`)**: Regional REST API with CORS configuration, stage `prod`, and Active Tracing enabled.
2. **DynamoDB Single-Table (`AWS::DynamoDB::Table`)**: On-demand billing (`PAY_PER_REQUEST`), GSI1, DynamoDB Streams (`NEW_AND_OLD_IMAGES`), Point-in-Time Recovery (PITR), and TTL on `ttl`.
3. **SQS Queues (`AWS::SQS::Queue`)**:
   - `DispatchQueue`: Main worker queue with 30s visibility timeout.
   - `DispatchDLQ`: Dead-letter queue with 14-day retention.
4. **Lambda Functions (`AWS::Serverless::Function`)**: 12 modular micro-functions bundled with esbuild (ESM, minification, tree-shaking, Node 22.x on ARM64).
5. **CloudWatch Alarms (`AWS::CloudWatch::Alarm`)**:
   - `LambdaErrorsAlarm` & `LambdaErrorsSecondaryAlarm`: Monitor `Errors` metric across all 12 stack Lambdas (6 functions per alarm, Statistic: Sum, EvaluationPeriods: 1).
   - `DynamoDBReadThrottleAlarm`: Monitors `ReadThrottleEvents` on `InventoryTable`.
   - `DynamoDBWriteThrottleAlarm`: Monitors `WriteThrottleEvents` on `InventoryTable`.
   - `DispatchDLQAlarm`: Monitors `ApproximateNumberOfMessagesVisible >= 1` on `DispatchDLQ`.
   - `StreamDLQAlarm`: Monitors `ApproximateNumberOfMessagesVisible >= 1` on `StreamDLQ`.

---

## CloudWatch Monitoring & Metrics

### Automated Alarms

| Alarm Name | Metric | Namespace | Evaluation / Period | Threshold | Description |
|---|---|---|---|---|---|
| `LambdaErrorsAlarm` | `Errors` | `AWS/Lambda` | 1 period / 60s | $\ge 1$ | Alerts on unhandled Lambda errors across the first 6 backend functions |
| `LambdaErrorsSecondaryAlarm` | `Errors` | `AWS/Lambda` | 1 period / 60s | $\ge 1$ | Alerts on unhandled Lambda errors across the remaining 6 backend functions |
| `DynamoDBReadThrottleAlarm` | `ReadThrottleEvents` | `AWS/DynamoDB` | 1 period / 60s | $\ge 1$ | Alerts when DynamoDB read requests are throttled |
| `DynamoDBWriteThrottleAlarm` | `WriteThrottleEvents` | `AWS/DynamoDB` | 1 period / 60s | $\ge 1$ | Alerts when DynamoDB write requests are throttled |
| `DispatchDLQAlarm` | `ApproximateNumberOfMessagesVisible` | `AWS/SQS` | 1 period / 60s | $\ge 1$ | Alerts when failed dispatch jobs reach the Dispatch Dead Letter Queue |
| `StreamDLQAlarm` | `ApproximateNumberOfMessagesVisible` | `AWS/SQS` | 1 period / 60s | $\ge 1$ | Alerts when failed DynamoDB Stream outbox records reach `StreamDLQ` |

### Custom CloudWatch EMF Metrics
- `StockMovementEvents` (Count): Total stock movement transactions processed by stream.
- `StreamInwardReceivedKg` (Count): Total inward grain volume projected via stream.
- `StreamOutwardDispatchedKg` (Count): Total outward grain volume projected via stream.
- `GodownUtilizationPct` (Percent): Real-time godown capacity utilization percentage.
- `CapacityInconsistencyDetected` (Count): Invariant check failures ($\text{stock} + \text{available} \ne \text{capacity}$).

---

## Project Structure

```text
├── template.yaml                  # AWS SAM Infrastructure as Code template
├── package.json                   # Dependencies & Scripts
├── tsconfig.json                  # TypeScript 5 Compiler Configuration (ESM)
├── jest.config.js                 # Jest Test Configuration
├── .gitignore                     # Git ignore rules for build artifacts & logs
├── src/
│   ├── handlers/                  # AWS Lambda Handlers (Entrypoints)
│   │   ├── createGodown.ts        # POST /godowns
│   │   ├── getGodown.ts           # GET /godowns, GET /godowns/{id}
│   │   ├── getCapacity.ts         # GET /godowns/{id}/capacity
│   │   ├── getInventory.ts        # GET /godowns/{id}/inventory, GET .../{sku}
│   │   ├── getMovements.ts        # GET /godowns/{id}/movements
│   │   ├── createReceipt.ts       # POST /godowns/{id}/receipts
│   │   ├── getReceipt.ts          # GET /receipts/{id}
│   │   ├── createDispatch.ts      # POST /godowns/{id}/dispatches
│   │   ├── getDispatch.ts         # GET /dispatches/{id}, GET /godowns/{id}/dispatches
│   │   ├── dispatchWorker.ts      # SQS Async Dispatch Consumer & DLQ Retry
│   │   ├── streamProcessor.ts     # DynamoDB Streams Projection & EMF Metrics
│   │   └── health.ts              # GET /health
│   ├── domain/                    # Domain Layer
│   │   ├── models.ts              # Domain Entities, Types, Models
│   │   └── errors.ts              # Domain-Specific Error Hierarchy (400, 404, 409, 422)
│   ├── repositories/              # Data Access Layer (DynamoDB)
│   │   ├── godownRepository.ts    # Godown metadata queries
│   │   ├── inventoryRepository.ts # Atomic transactions for receipt & dispatch
│   │   ├── dispatchRepository.ts  # GSI1 queries and status updates
│   │   └── idempotencyRepository.ts # Idempotency lock persistence (TTL)
│   ├── services/                  # Business Logic Layer
│   │   ├── inventoryService.ts    # Receipt processing, capacity checks, inventory
│   │   └── dispatchService.ts     # Dispatch processing, stock checks, SQS publisher
│   ├── validation/                # Validation Layer
│   │   └── schemas.ts             # Zod input schemas and validation helpers
│   └── utils/                     # Infrastructure & Helpers
│       ├── dynamoClient.ts        # DynamoDB Document Client
│       ├── sqsClient.ts           # SQS Client
│       ├── logger.ts              # AWS Lambda Powertools Logger
│       ├── metrics.ts             # AWS Lambda Powertools EMF Metrics
│       └── response.ts            # API Gateway Response & Error Helpers
├── tests/
│   └── unit/                      # Comprehensive Unit & Mock Test Suites
│       ├── apiHandlers.test.ts    # API Gateway Handlers Test Suite
│       ├── inventoryService.test.ts # Inward & Outward Service Logic Tests
│       ├── dispatchWorker.test.ts # SQS Consumer & DLQ Retry Tests
│       ├── streamProcessor.test.ts # DynamoDB Stream & EMF Metric Tests
│       ├── repositories.test.ts   # DynamoDB TransactWrite & Exception Tests
│       ├── schemas.test.ts        # Zod Schemas Validation Tests
│       └── cloudwatchAlarms.test.ts # AWS SAM IaC & CloudWatch Alarms Verification
└── events/                        # Sample Local Testing Payloads
    ├── create-receipt.json        # Sample Receipt Proxy Event
    └── create-dispatch.json       # Sample Dispatch Proxy Event
```

---

## Architectural Decision Records (ADRs)

- **Why Amazon DynamoDB Single-Table Design?**
  Guarantees single-digit millisecond latency at any scale, allows multi-entity atomic transactions (`TransactWriteItems`), and avoids relational join latency while maintaining data integrity through conditional expressions.
- **Why DynamoDB Streams for Stock Projections?**
  Decouples analytical projections and real-time metric emission from the critical write path. Stream consumers process events asynchronously without adding latency to API requests.
- **Why Amazon SQS for Dispatch Decoupling?**
  Outward dispatch requires communication with external weighbridge hardware and enterprise ERP systems. SQS absorbs traffic spikes, prevents downstream timeouts, and provides automatic retries and DLQ isolation for poison pills.
- **Why AWS SAM for Infrastructure as Code?**
  Provides native CloudFormation compatibility, local testing support (`sam local`), parameterized deployments across staging/prod, and built-in esbuild bundling for optimized Lambda cold starts.

---

## Local Development & Testing

### 1. Install Dependencies
```bash
npm install
```

### 2. Type Checking & Build
```bash
npm run lint    # Runs tsc --noEmit
npm run build   # Compiles TypeScript to ./dist
```

### 3. Run Test Suite
```bash
npm test
```

### 4. Run Test Coverage
```bash
npm run test:coverage
```

---

## AWS Deployment

### Prerequisites
- AWS CLI configured (`aws configure` — default region: `ap-southeast-2`)
- AWS SAM CLI installed

### Deploy to AWS Cloud (`ap-southeast-2`)
```bash
# 1. Build Lambda packages using SAM
sam build

# 2. Deploy using guided interactive setup (select region: ap-southeast-2)
sam deploy --guided

# 3. Subsequent deployments (uses saved region = "ap-southeast-2" in samconfig.toml)
sam deploy
```

### Local API Emulation
```bash
# Start local API Gateway emulator
sam local start-api

# Invoke function with sample event payload
sam local invoke CreateReceiptFunction -e events/create-receipt.json
```

### CI/CD (GitHub Actions & OIDC)
- **Pull requests (`main`)**: Run `pytest -v`, `sam validate --lint`, and `sam build` with read-only permissions and no AWS credentials.
- **Push to `main`**: Runs the same checks, then deploys to `ap-southeast-2` inside the `production` GitHub environment (with manual reviewer approval) using GitHub OIDC (`vars.AWS_DEPLOY_ROLE_ARN`, no stored AWS access keys).
- **Deploy IAM Scoping Note**: All 12 Lambda execution roles are capped by `GrainOS-LambdaPermissionsBoundary` (via `Globals.Function.PermissionsBoundary` in `template.yaml`). In `GrainOS-GitHubActions-DeployRole`, Lambda, IAM role, DynamoDB, SQS, S3, CloudFormation, and CloudWatch Alarm mutations are scoped to stack resource names/prefixes and `ap-southeast-2`, while **API Gateway (`/restapis/*`) and Cognito (`userpool/*` / `CreateUserPool`) permissions are region-wide in `ap-southeast-2`** because AWS generates their IDs at creation time.
