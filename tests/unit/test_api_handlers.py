"""Unit tests for API Gateway Lambda handlers using moto (mirrors apiHandlers.test.ts)."""

import json
from handlers.create_dispatch import handler as create_dispatch_handler
from handlers.create_godown import handler as create_godown_handler
from handlers.create_receipt import handler as create_receipt_handler
from handlers.get_capacity import handler as get_capacity_handler
from handlers.get_dispatch import handler as get_dispatch_handler
from handlers.get_godown import handler as get_godown_handler
from handlers.get_inventory import handler as get_inventory_handler
from handlers.get_movements import handler as get_movements_handler
from handlers.get_receipt import handler as get_receipt_handler
from handlers.health import handler as health_handler


def make_event(**overrides):
    base = {
        "body": None,
        "headers": {},
        "httpMethod": "GET",
        "isBase64Encoded": False,
        "path": "/",
        "pathParameters": None,
        "queryStringParameters": None,
        "requestContext": {"stage": "prod", "requestId": "req-001"},
        "resource": "/",
    }
    base.update(overrides)
    return base


class TestHealthHandler:
    def test_return_200_healthy(self, aws_env, lambda_context):
        response = health_handler(make_event(path="/health", httpMethod="GET"), lambda_context)
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["data"]["status"] == "HEALTHY"


class TestCreateGodownHandler:
    def test_create_godown_and_return_201(self, mocked_aws, lambda_context):
        event = make_event(
            httpMethod="POST",
            body=json.dumps(
                {
                    "name": "Main Facility",
                    "location": "Amritsar, Punjab",
                    "capacityKg": 500000,
                }
            ),
        )
        response = create_godown_handler(event, lambda_context)
        assert response["statusCode"] == 201
        body = json.loads(response["body"])
        assert body["data"]["name"] == "Main Facility"
        assert body["data"]["godownId"].startswith("GDN-")

    def test_return_400_on_invalid_payload(self, mocked_aws, lambda_context):
        event = make_event(
            httpMethod="POST",
            body=json.dumps({"name": "", "location": "", "capacityKg": -10}),
        )
        response = create_godown_handler(event, lambda_context)
        assert response["statusCode"] == 400

    def test_return_400_on_malformed_json_body(self, mocked_aws, lambda_context):
        event = make_event(httpMethod="POST", body="{not-valid-json")
        response = create_godown_handler(event, lambda_context)
        assert response["statusCode"] == 400
        assert json.loads(response["body"])["error"]["code"] == "VALIDATION_ERROR"


class TestGetGodownHandler:
    def test_return_godown_details_when_id_provided(self, mocked_aws, lambda_context):
        created = json.loads(
            create_godown_handler(
                make_event(
                    httpMethod="POST",
                    body=json.dumps(
                        {"name": "Central Godown", "location": "Punjab", "capacityKg": 100000}
                    ),
                ),
                lambda_context,
            )["body"]
        )["data"]

        response = get_godown_handler(
            make_event(pathParameters={"godownId": created["godownId"]}),
            lambda_context,
        )
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["data"]["godownId"] == created["godownId"]

    def test_return_404_when_godown_not_found(self, mocked_aws, lambda_context):
        response = get_godown_handler(
            make_event(pathParameters={"godownId": "GDN-NOT-FOUND"}),
            lambda_context,
        )
        assert response["statusCode"] == 404


def _seed_godown_and_receipt(lambda_context, capacity_kg=100000, receipt_kg=40000):
    godown = json.loads(
        create_godown_handler(
            make_event(
                httpMethod="POST",
                body=json.dumps(
                    {"name": "Central Godown", "location": "Punjab", "capacityKg": capacity_kg}
                ),
            ),
            lambda_context,
        )["body"]
    )["data"]
    receipt = json.loads(
        create_receipt_handler(
            make_event(
                httpMethod="POST",
                pathParameters={"godownId": godown["godownId"]},
                headers={"Idempotency-Key": f"seed-{godown['godownId']}"},
                body=json.dumps(
                    {
                        "commodity": "WHEAT",
                        "variety": "SHARBATI",
                        "quantityKg": receipt_kg,
                        "supplierId": "SUP-01",
                        "vehicleNumber": "PB-10-AZ-1111",
                    }
                ),
            ),
            lambda_context,
        )["body"]
    )["data"]
    return godown, receipt


class TestGetCapacityHandler:
    def test_return_capacity_overview(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 40000)
        response = get_capacity_handler(
            make_event(pathParameters={"godownId": godown["godownId"]}),
            lambda_context,
        )
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["data"]["utilizationPercentage"] == 40.0


class TestGetInventoryHandler:
    def test_return_inventory_items_list(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        response = get_inventory_handler(
            make_event(pathParameters={"godownId": godown["godownId"]}),
            lambda_context,
        )
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert len(body["data"]) == 1

    def test_return_specific_sku_inventory(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        response = get_inventory_handler(
            make_event(
                pathParameters={
                    "godownId": godown["godownId"],
                    "commodity": "WHEAT",
                    "variety": "SHARBATI",
                }
            ),
            lambda_context,
        )
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["data"]["commodity"] == "WHEAT"
        assert body["data"]["variety"] == "SHARBATI"
        assert body["data"]["quantityKg"] == 30000

    def test_return_400_on_invalid_sku_query_param(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        response = get_inventory_handler(
            make_event(
                pathParameters={"godownId": godown["godownId"]},
                queryStringParameters={"sku": "INVALIDSKU"},
            ),
            lambda_context,
        )
        assert response["statusCode"] == 400


class TestGetMovementsHandler:
    def test_return_movements_ledger_with_pagination(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 20000)
        response = get_movements_handler(
            make_event(
                pathParameters={"godownId": godown["godownId"]},
                queryStringParameters={"limit": "10", "type": "RECEIPT"},
            ),
            lambda_context,
        )
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert len(body["data"]) == 1


class TestCreateAndGetReceiptHandlers:
    def test_process_receipt_and_return_201(self, mocked_aws, lambda_context):
        godown = json.loads(
            create_godown_handler(
                make_event(
                    httpMethod="POST",
                    body=json.dumps(
                        {"name": "Central Godown", "location": "Punjab", "capacityKg": 100000}
                    ),
                ),
                lambda_context,
            )["body"]
        )["data"]

        response = create_receipt_handler(
            make_event(
                httpMethod="POST",
                pathParameters={"godownId": godown["godownId"]},
                headers={"Idempotency-Key": "rcp-key-101"},
                body=json.dumps(
                    {
                        "commodity": "WHEAT",
                        "variety": "SHARBATI",
                        "quantityKg": 20000,
                        "supplierId": "SUP-01",
                        "vehicleNumber": "PB-10-AZ-1111",
                    }
                ),
            ),
            lambda_context,
        )
        assert response["statusCode"] == 201
        body = json.loads(response["body"])
        assert body["data"]["receiptId"].startswith("RCP-")

    def test_get_receipt_details(self, mocked_aws, lambda_context):
        _, receipt = _seed_godown_and_receipt(lambda_context, 100000, 20000)
        response = get_receipt_handler(
            make_event(pathParameters={"receiptId": receipt["receiptId"]}),
            lambda_context,
        )
        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["data"]["receiptId"] == receipt["receiptId"]

    def test_return_404_when_receipt_godown_mismatched(self, mocked_aws, lambda_context):
        _, receipt = _seed_godown_and_receipt(lambda_context, 100000, 20000)
        response = get_receipt_handler(
            make_event(
                pathParameters={"godownId": "GDN-WRONG", "receiptId": receipt["receiptId"]}
            ),
            lambda_context,
        )
        assert response["statusCode"] == 404


class TestCreateAndGetDispatchHandlers:
    def test_process_dispatch_and_return_202_with_sqs(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        response = create_dispatch_handler(
            make_event(
                httpMethod="POST",
                pathParameters={"godownId": godown["godownId"]},
                headers={"Idempotency-Key": "dsp-key-101"},
                body=json.dumps(
                    {
                        "commodity": "WHEAT",
                        "variety": "SHARBATI",
                        "quantityKg": 10000,
                        "buyerId": "BUYER-01",
                        "vehicleNumber": "HR-26-BQ-5555",
                    }
                ),
            ),
            lambda_context,
        )
        assert response["statusCode"] == 202
        body = json.loads(response["body"])
        assert body["data"]["dispatchId"].startswith("DSP-")
        assert body["data"]["status"] == "PENDING"

    def test_get_dispatch_by_id(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        dispatch = json.loads(
            create_dispatch_handler(
                make_event(
                    httpMethod="POST",
                    pathParameters={"godownId": godown["godownId"]},
                    body=json.dumps(
                        {
                            "commodity": "WHEAT",
                            "variety": "SHARBATI",
                            "quantityKg": 10000,
                            "buyerId": "BUYER-01",
                            "vehicleNumber": "HR-26-BQ-5555",
                        }
                    ),
                ),
                lambda_context,
            )["body"]
        )["data"]

        by_id = get_dispatch_handler(
            make_event(pathParameters={"dispatchId": dispatch["dispatchId"]}),
            lambda_context,
        )
        assert by_id["statusCode"] == 200
        assert json.loads(by_id["body"])["data"]["dispatchId"] == dispatch["dispatchId"]

    def test_list_dispatches_by_godown(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        create_dispatch_handler(
            make_event(
                httpMethod="POST",
                pathParameters={"godownId": godown["godownId"]},
                body=json.dumps(
                    {
                        "commodity": "WHEAT",
                        "variety": "SHARBATI",
                        "quantityKg": 10000,
                        "buyerId": "BUYER-01",
                        "vehicleNumber": "HR-26-BQ-5555",
                    }
                ),
            ),
            lambda_context,
        )

        listed = get_dispatch_handler(
            make_event(pathParameters={"godownId": godown["godownId"]}),
            lambda_context,
        )
        assert listed["statusCode"] == 200
        assert len(json.loads(listed["body"])["data"]) == 1

    def test_return_404_when_dispatch_godown_mismatched(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        dispatch = json.loads(
            create_dispatch_handler(
                make_event(
                    httpMethod="POST",
                    pathParameters={"godownId": godown["godownId"]},
                    body=json.dumps(
                        {
                            "commodity": "WHEAT",
                            "variety": "SHARBATI",
                            "quantityKg": 10000,
                            "buyerId": "BUYER-01",
                            "vehicleNumber": "HR-26-BQ-5555",
                        }
                    ),
                ),
                lambda_context,
            )["body"]
        )["data"]

        resp = get_dispatch_handler(
            make_event(
                pathParameters={"godownId": "GDN-WRONG", "dispatchId": dispatch["dispatchId"]}
            ),
            lambda_context,
        )
        assert resp["statusCode"] == 404

    def test_return_400_on_invalid_dispatch_query_params(self, mocked_aws, lambda_context):
        godown, _ = _seed_godown_and_receipt(lambda_context, 100000, 30000)
        resp_bad_limit = get_dispatch_handler(
            make_event(
                pathParameters={"godownId": godown["godownId"]},
                queryStringParameters={"limit": "abc"},
            ),
            lambda_context,
        )
        assert resp_bad_limit["statusCode"] == 400

        resp_bad_status = get_dispatch_handler(
            make_event(
                pathParameters={"godownId": godown["godownId"]},
                queryStringParameters={"status": "INVALID_STATUS"},
            ),
            lambda_context,
        )
        assert resp_bad_status["statusCode"] == 400
