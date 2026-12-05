"""Unit tests for Pydantic validation schemas (mirrors schemas.test.ts)."""

from datetime import datetime, timezone
from decimal import Decimal
import pytest
from domain.errors import ValidationError
from validation.schemas import (
    CreateDispatchSchema,
    CreateGodownSchema,
    CreateReceiptSchema,
    DispatchJobMessageSchema,
    QueryMovementsSchema,
    validate_payload,
)


class TestCreateGodownSchema:
    def test_valid_godown_input(self):
        data = {
            "name": "Central Godown A",
            "location": "Karnal, Haryana",
            "capacityKg": 500000,
        }
        result = validate_payload(CreateGodownSchema, data)
        assert result.model_dump() == data

    def test_reject_negative_or_zero_capacity(self):
        with pytest.raises(ValidationError):
            validate_payload(
                CreateGodownSchema,
                {"name": "Invalid Godown", "location": "Delhi", "capacityKg": 0},
            )
        with pytest.raises(ValidationError):
            validate_payload(
                CreateGodownSchema,
                {"name": "Invalid Godown", "location": "Delhi", "capacityKg": -100},
            )

    def test_reject_short_names_or_missing_fields(self):
        with pytest.raises(ValidationError):
            validate_payload(
                CreateGodownSchema,
                {"name": "A", "location": "Delhi", "capacityKg": 1000},
            )


class TestCreateReceiptSchema:
    def test_valid_receipt_payload_and_vehicle_normalization(self):
        data = {
            "commodity": "WHEAT",
            "variety": "SHARBATI",
            "grossWeightKg": 35000,
            "tareWeightKg": 10000,
            "supplierId": "SUP-001",
            "vehicleNumber": "  pb-01-ab-1234  ",
        }
        result = validate_payload(CreateReceiptSchema, data)
        assert result.grossWeightKg == Decimal("35000")
        assert result.tareWeightKg == Decimal("10000")
        assert result.netWeightKg == Decimal("25000")
        assert isinstance(result.netWeightKg, Decimal)
        assert result.vehicleNumber == "PB-01-AB-1234"

    def test_decimal_weights_preserve_exact_precision_and_zero_tare(self):
        result = validate_payload(
            CreateReceiptSchema,
            {
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "grossWeightKg": Decimal("1000.3"),
                "tareWeightKg": Decimal("0.1"),
                "supplierId": "SUP-001",
                "vehicleNumber": "pb-01-ab-1234",
            },
        )
        assert result.netWeightKg == Decimal("1000.2")
        assert isinstance(result.netWeightKg, Decimal)

        zero_tare = validate_payload(
            CreateReceiptSchema,
            {
                "commodity": "WHEAT",
                "variety": "SHARBATI",
                "grossWeightKg": Decimal("500.5"),
                "tareWeightKg": 0,
                "supplierId": "SUP-001",
                "vehicleNumber": "PB-01-AB-1234",
            },
        )
        assert zero_tare.netWeightKg == Decimal("500.5")

    def test_reject_invalid_weights_client_net_quantity_and_missing_fields(self):
        base = {
            "commodity": "WHEAT",
            "variety": "SHARBATI",
            "grossWeightKg": 35000,
            "tareWeightKg": 10000,
            "supplierId": "SUP-001",
            "vehicleNumber": "PB-01-AB-1234",
        }
        invalid_variants = [
            {**base, "commodity": ""},
            {**base, "grossWeightKg": 0},
            {**base, "grossWeightKg": -100},
            {**base, "tareWeightKg": -1},
            {**base, "grossWeightKg": 10000, "tareWeightKg": 10000},
            {**base, "grossWeightKg": 10000, "tareWeightKg": 12000},
            {**base, "netWeightKg": 25000},
            {**base, "quantityKg": 25000},
            {**base, "vehicleNumber": "AB"},
            {**base, "vehicleNumber": "A" * 21},
            {k: v for k, v in base.items() if k != "grossWeightKg"},
            {k: v for k, v in base.items() if k != "tareWeightKg"},
            {k: v for k, v in base.items() if k != "vehicleNumber"},
        ]
        for payload in invalid_variants:
            with pytest.raises(ValidationError):
                validate_payload(CreateReceiptSchema, payload)


class TestCreateDispatchSchema:
    def test_valid_dispatch_payload(self):
        data = {
            "commodity": "RICE",
            "variety": "BASMATI_1121",
            "quantityKg": 15000,
            "buyerId": "BUYER-AGRO-77",
            "vehicleNumber": "HR-10-XY-9876",
        }
        result = validate_payload(CreateDispatchSchema, data)
        assert result.model_dump() == data

    def test_reject_non_positive_quantity(self):
        with pytest.raises(ValidationError):
            validate_payload(
                CreateDispatchSchema,
                {
                    "commodity": "RICE",
                    "variety": "BASMATI_1121",
                    "quantityKg": -500,
                    "buyerId": "BUYER-AGRO-77",
                    "vehicleNumber": "HR-10-XY-9876",
                },
            )


class TestDispatchJobMessageSchema:
    def test_valid_sqs_dispatch_message_payload(self):
        data = {
            "dispatchId": "DSP-12345678",
            "godownId": "GDN-ALPHA-01",
            "commodity": "MAIZE",
            "variety": "YELLOW_CORN",
            "quantityKg": 10000,
            "buyerId": "BUYER-FEED-01",
            "vehicleNumber": "KA-01-EF-4321",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        result = validate_payload(DispatchJobMessageSchema, data)
        assert result.model_dump() == data


class TestQueryMovementsSchema:
    def test_parse_and_coerce_valid_query_params(self):
        data = {"limit": "25", "type": "RECEIPT"}
        result = validate_payload(QueryMovementsSchema, data)
        assert result.limit == 25
        assert result.type == "RECEIPT"
