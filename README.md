# Event-Driven Warehouse Inventory Backend (GrainOS)

[![GrainOS CI/CD](https://github.com/atharv3005/Event-Driven-Warehouse-Inventory/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/atharv3005/Event-Driven-Warehouse-Inventory/actions/workflows/ci-cd.yml)
[![Python](https://img.shields.io/badge/Python-3.13-blue.svg)](https://www.python.org/)
[![AWS SAM](https://img.shields.io/badge/AWS-SAM-orange.svg)](https://aws.amazon.com/serverless/sam/)
[![DynamoDB](https://img.shields.io/badge/DynamoDB-Single--Table-purple.svg)](https://aws.amazon.com/dynamodb/)
[![pytest](https://img.shields.io/badge/Tests-77%20Passed-brightgreen.svg)](https://docs.pytest.org/)

A portfolio serverless backend built for **GrainOS** (commodity warehouse / godown operations) using **Python 3.13**, **AWS SAM**, **Amazon API Gateway**, **AWS Lambda**, **Amazon DynamoDB**, **Amazon SQS**, **Amazon Cognito**, and **Amazon CloudWatch**. It tracks godown capacity, inward weighbridge stock receipts, per-SKU balances, movement ledgers, and asynchronous outward dispatches with atomic conditional transactions and DynamoDB Streams outbox delivery. All weights (`grossWeightKg`, `tareWeightKg`, `quantityKg`) are entered through the REST API — there is no physical weighbridge or ERP hardware integration.

---

## Architecture

```mermaid
flowchart TD
    Client["HTTP Client"]
    Cognito["Amazon Cognito User Pool (JWT Auth)"]
    APIGW["Amazon API Gateway (/prod)"]
    ApiLambdas["10 API Lambdas (Python 3.13 / ARM64)"]
    DDB[("DynamoDB: GrainOS-InventoryTable (Single-Table, GSI1, Streams, TTL)")]
    StreamProc["StreamProcessorFunction (Outbox + EMF Audit)"]
    StreamDLQ["SQS: GrainOS-StreamDLQ (OnFailure Metadata)"]
    DispatchQ["SQS: GrainOS-DispatchQueue (MaxReceiveCount: 3)"]
    Worker["DispatchWorkerFunction (Idempotent Consumer)"]
    DispatchDLQ["SQS: GrainOS-DispatchDLQ (Poison-Pill Queue)"]

    Client -->|"Sign in (ADMIN_USER_PASSWORD_AUTH)"| Cognito
    Client -->|"REST + Bearer IdToken"| APIGW
    Cognito -.->|"Verify JWT"| APIGW
    APIGW --> ApiLambdas
    ApiLambdas -->|"TransactWriteItems / GetItem / Query"| DDB
    DDB -->|"DynamoDB Streams (INSERT)"| StreamProc
    StreamProc -.->|"OnFailure after 3 retries"| StreamDLQ
    StreamProc -->|"Enqueue PENDING dispatch"| DispatchQ
    DispatchQ -->|"Batch Event Source Mapping"| Worker
    DispatchQ -.->|"Redrive after 3 retries"| DispatchDLQ
    Worker -->|"Conditional Update to PROCESSED"| DDB
```

---

## Key Design Decisions

- **Atomic Transactions (`TransactWriteItems`)**: Every inward receipt and outward dispatch atomically updates godown stock/capacity (`availableCapacityKg >= netWeightKg` or `quantityKg >= dispatchQty`), writes the receipt/dispatch record, appends an immutable movement ledger item, upserts the SKU balance, and stores an optional idempotency lock in one DynamoDB transaction.
- **API Idempotency**: Requests carrying an `Idempotency-Key` header store a 24-hour TTL lock record (`IDEMPOTENCY#<key>`) inside the transaction and replay the cached response with `X-Idempotent-Replay: true` without mutating stock again.
- **End-to-End `Decimal` Arithmetic**: Incoming JSON floats are parsed directly with `parse_float=Decimal`, kept as `Decimal` through Pydantic validation, service math, DynamoDB writes/reads, and stream consistency checks (`currentStockKg + availableCapacityKg == capacityKg`), and converted to JSON numbers only when serializing responses.
- **DynamoDB Streams Transactional Outbox**: `CreateDispatchFunction` does not call SQS directly; instead, `StreamProcessorFunction` reads `INSERT` events for `PENDING` dispatches and publishes jobs to `GrainOS-DispatchQueue` with `ReportBatchItemFailures`, `BisectBatchOnFunctionError: true`, `STREAM_EVENT#<eventID>` metric deduplication, and `GrainOS-StreamDLQ` on failure.
- **Least-Privilege IAM & Permissions Boundary**: Every Lambda has per-function environment variables and minimal IAM permissions capped globally in `template.yaml` by `GrainOS-LambdaPermissionsBoundary`. All API endpoints are protected by `CognitoAuthorizer` with `AllowAdminCreateUserOnly: true`.
- **SHA-Pinned GitHub Actions + OIDC**: Pull requests run `pytest`, `sam validate --lint`, and `sam build` with read-only permissions and no AWS access. Pushes to `main` deploy to `ap-southeast-2` through a manual-approval `production` GitHub environment using GitHub OIDC (`vars.AWS_DEPLOY_ROLE_ARN`, no stored AWS access keys).

---

## API Endpoints

All endpoints require an `Authorization: Bearer <IdToken>` header from `CognitoUserPool`.

| Method & Path | Purpose | Success Status |
| :--- | :--- | :--- |
| `GET /health` | Service health and Python version | `200 OK` |
| `POST /godowns` | Register a warehouse storage facility (`godown`) | `201 Created` |
| `GET /godowns` | List all registered godowns | `200 OK` |
| `GET /godowns/{godownId}` | Get details for one godown | `200 OK` |
| `GET /godowns/{godownId}/capacity` | Capacity summary, utilization %, and SKU breakdown | `200 OK` |
| `GET /godowns/{godownId}/inventory` | List SKU balances (supports `?commodity=&variety=` or `?sku=`) | `200 OK` |
| `GET /godowns/{godownId}/inventory/{commodity}/{variety}` | Get inventory for a specific SKU | `200 OK` |
| `GET /godowns/{godownId}/movements` | Query movement ledger (`limit`, `type`, `startTime`, `endTime`) | `200 OK` |
| `POST /godowns/{godownId}/receipts` | Record inward weighbridge receipt (`Idempotency-Key` supported) | `201 Created` |
| `GET /receipts/{receiptId}` | Get receipt by ID | `200 OK` |
| `GET /godowns/{godownId}/receipts/{receiptId}` | Get receipt verified against `godownId` | `200 OK` |
| `POST /godowns/{godownId}/dispatches` | Create outward dispatch (`PENDING` -> async `PROCESSED`) | `202 Accepted` |
| `GET /dispatches/{dispatchId}` | Get dispatch by ID | `200 OK` |
| `GET /godowns/{godownId}/dispatches/{dispatchId}` | Get dispatch verified against `godownId` | `200 OK` |
| `GET /godowns/{godownId}/dispatches` | List dispatches via `GSI1` (`status`, `limit`) | `200 OK` |

### Request & Response Examples

#### 1. Create Godown (`POST /godowns`)
```json
// Request
{
  "name": "Mumbai Central Godown",
  "location": "Mumbai",
  "capacityKg": 100000
}
```
```json
// Response (201 Created)
{
  "success": true,
  "data": {
    "godownId": "GDN-5C99092F",
    "name": "Mumbai Central Godown",
    "location": "Mumbai",
    "capacityKg": 100000,
    "currentStockKg": 0,
    "availableCapacityKg": 100000,
    "createdAt": "2026-12-05T20:18:17.726334Z",
    "updatedAt": "2026-12-05T20:18:17.726334Z"
  }
}
```

#### 2. Create Weighbridge Receipt (`POST /godowns/{godownId}/receipts`)
`grossWeightKg > 0`, `tareWeightKg >= 0`, and `tareWeightKg < grossWeightKg` are required; `vehicleNumber` is trimmed and uppercased (`3`–`20` chars). Client-supplied `netWeightKg` or `quantityKg` is rejected with `400`.
```json
// Request
{
  "commodity": "WHEAT",
  "variety": "SHARBATI",
  "grossWeightKg": 1000.3,
  "tareWeightKg": 0.1,
  "supplierId": "SUP-02",
  "vehicleNumber": "  mh-01-ab-1234  "
}
```
```json
// Response (201 Created)
{
  "success": true,
  "data": {
    "receiptId": "RCP-BDB7515F",
    "godownId": "GDN-5C99092F",
    "commodity": "WHEAT",
    "variety": "SHARBATI",
    "sku": "WHEAT-SHARBATI",
    "grossWeightKg": 1000.3,
    "tareWeightKg": 0.1,
    "netWeightKg": 1000.2,
    "quantityKg": 1000.2,
    "supplierId": "SUP-02",
    "vehicleNumber": "MH-01-AB-1234",
    "receivedAt": "2026-12-05T20:55:27.669303Z",
    "status": "RECEIVED"
  }
}
```

#### 3. Create & Poll Dispatch (`POST /godowns/{godownId}/dispatches`, `GET /dispatches/{dispatchId}`)
```json
// Request
{
  "commodity": "WHEAT",
  "variety": "SHARBATI",
  "quantityKg": 500.15,
  "buyerId": "BUY-02",
  "vehicleNumber": "MH-01-CD-9999"
}
```
```json
// Response (202 Accepted) -> updates asynchronously to status "PROCESSED"
{
  "success": true,
  "data": {
    "dispatchId": "DSP-4F8B7153",
    "godownId": "GDN-5C99092F",
    "commodity": "WHEAT",
    "variety": "SHARBATI",
    "sku": "WHEAT-SHARBATI",
    "quantityKg": 500.15,
    "buyerId": "BUY-02",
    "vehicleNumber": "MH-01-CD-9999",
    "status": "PENDING",
    "createdAt": "2026-12-05T20:57:38.172479Z"
  }
}
```

---

## Local Setup, Tests & Deployment

### Prerequisites
- Python **3.13**, AWS CLI v2, and AWS SAM CLI
- Pre-created IAM permissions boundary policy `arn:aws:iam::<account-id>:policy/GrainOS-LambdaPermissionsBoundary` (referenced by `template.yaml`)

### 1. Local Setup & Unit Tests (`pytest` + `moto`)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -v
```
All unit tests mock DynamoDB and SQS locally with `moto` (`77 passed`, zero AWS account calls required).

### 2. Validate, Build & Deploy (`ap-southeast-2`)
```bash
sam validate --lint
sam build
sam deploy --guided
```
Recommended values for `--guided`: Stack Name `grainos-inventory`, Region `ap-southeast-2`, `Environment=prod`, `AlarmThresholdErrors=1`. Subsequent deploys use `sam deploy` (with gitignored `samconfig.toml`) or GitHub Actions on push to `main`.

### 3. Create a Cognito Test User (Without Hardcoding Passwords)
Because `CognitoUserPool` sets `AllowAdminCreateUserOnly: true` and `ALLOW_ADMIN_USER_PASSWORD_AUTH`, create a test user interactively in your terminal and prompt for the password securely:
```powershell
$REGION = "ap-southeast-2"
$POOL_ID = "<CognitoUserPoolId>"
$CLIENT_ID = "<CognitoUserPoolClientId>"
$EMAIL = Read-Host "Test user email"
$SEC_PW = Read-Host "Password (min 8 chars, upper+lower+number)" -AsSecureString
$PW = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto([System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($SEC_PW))

aws cognito-idp admin-create-user --region $REGION --user-pool-id $POOL_ID --username $EMAIL --user-attributes Name=email,Value=$EMAIL Name=email_verified,Value=true --message-action SUPPRESS
aws cognito-idp admin-set-user-password --region $REGION --user-pool-id $POOL_ID --username $EMAIL --password $PW --permanent
$ID_TOKEN = aws cognito-idp admin-initiate-auth --region $REGION --user-pool-id $POOL_ID --client-id $CLIENT_ID --auth-flow ADMIN_USER_PASSWORD_AUTH --auth-parameters "USERNAME=$EMAIL,PASSWORD=$PW" --query "AuthenticationResult.IdToken" --output text
$PW = $null; [GC]::Collect()
```
Pass `-H "Authorization: Bearer $ID_TOKEN"` to `<ApiEndpoint>`.

---

## Recovery for Failed Dispatches (`StreamDLQ` / `DispatchDLQ`)

- **`StreamDLQ` (`DynamoDB Stream` `OnFailure`)**: Stores `DDBStreamBatchInfo` stream position metadata (`shardId`, `startSequenceNumber`, `endSequenceNumber`), **not** the full DynamoDB item. Inspect `StreamDLQ` or query `GSI1` for `STATUS#PENDING`, retrieve the dispatch within DynamoDB Streams' 24-hour window, fix the underlying issue, and re-enqueue to `GrainOS-DispatchQueue`.
- **`DispatchDLQ` (SQS worker failure after 3 retries)**: Stores the full JSON message payload. Redrive back to `GrainOS-DispatchQueue` after fixing the downstream failure; `DispatchWorkerFunction` uses a conditional DynamoDB update (`#status = PENDING`) so duplicate deliveries are idempotent.

---

## Known Limitations

- **No hardware integration**: Weighbridge weights are supplied via the HTTP API, and `DispatchWorkerFunction` simulates external ERP/weighbridge sync with a `50 ms` sleep.
- **Unimplemented domain workflows**: Stock reservation holds (`reservedQuantityKg` is always `0`), receipt/dispatch cancellation, and transitions to `FAILED` dispatch status are not implemented (poison-pill messages route to `DispatchDLQ`).
- **Deploy role wildcard scope**: In `GrainOS-GitHubActions-DeployRole`, **API Gateway (`/restapis/*`) and Cognito (`CreateUserPool` / `userpool/*`) permissions are region-wide in `ap-southeast-2`** because AWS assigns their resource IDs at creation time.
- **Demo cost controls**: DynamoDB Point-in-Time Recovery and API Gateway X-Ray tracing are disabled in `template.yaml`. Up to `12` custom EMF metric names exist under `GrainOS/Inventory` across all execution paths (AWS CloudWatch free tier covers `10` custom metrics/month).

---

## Cleanup (`sam delete`)

Remove the deployed CloudFormation stack and its DynamoDB table, SQS queues, API Gateway, Cognito pool, Lambdas, and CloudWatch alarms:
```bash
sam delete --stack-name grainos-inventory --region ap-southeast-2
```
*(Note: auto-created `/aws/lambda/grainos-inventory-*` CloudWatch log groups and the SAM S3 deployment bucket are not deleted automatically by `sam delete` unless removed separately.)*
