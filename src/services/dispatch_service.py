"""Dispatch business logic service (Transactional Outbox via DynamoDB Streams)."""

from datetime import datetime, timezone
from decimal import Decimal
import json
import time
from typing import Optional
import uuid

from domain.errors import (
    ConcurrencyConflictError,
    DispatchNotFoundError,
    GodownNotFoundError,
    InsufficientStockError,
)
from domain.models import (
    Dispatch,
    DispatchStatus,
    IdempotencyRecord,
    StockMovement,
    format_sku,
)
from repositories.dispatch_repository import DispatchRepository, dispatch_repository
from repositories.godown_repository import GodownRepository, godown_repository
from repositories.idempotency_repository import IdempotencyRepository, idempotency_repository
from repositories.inventory_repository import InventoryRepository, inventory_repository
from utils.logger import logger
from utils.metrics import MetricUnit, metrics
from utils.response import serialize_json
from validation.schemas import CreateDispatchSchema, DispatchJobMessageSchema


class DispatchService:
    def __init__(
        self,
        godown_repo: GodownRepository = godown_repository,
        inventory_repo: InventoryRepository = inventory_repository,
        dispatch_repo: DispatchRepository = dispatch_repository,
        idempotency_repo: IdempotencyRepository = idempotency_repository,
    ) -> None:
        self.godown_repo = godown_repo
        self.inventory_repo = inventory_repo
        self.dispatch_repo = dispatch_repo
        self.idempotency_repo = idempotency_repo

    def get_dispatch(
        self, dispatch_id: str, godown_id: Optional[str] = None
    ) -> Dispatch:
        dispatch = self.dispatch_repo.get_dispatch_by_id(dispatch_id)
        if not dispatch:
            raise DispatchNotFoundError(dispatch_id)
        if godown_id and dispatch.godownId != godown_id:
            raise DispatchNotFoundError(dispatch_id)
        return dispatch

    def list_dispatches(
        self,
        godown_id: str,
        status: Optional[DispatchStatus] = None,
        limit: int = 50,
    ) -> list[Dispatch]:
        godown = self.godown_repo.get_godown_by_id(godown_id)
        if not godown:
            raise GodownNotFoundError(godown_id)
        return self.dispatch_repo.list_dispatches_by_godown_and_status(godown_id, status, limit)

    def create_dispatch(
        self,
        godown_id: str,
        input_data: CreateDispatchSchema,
        idempotency_key: Optional[str] = None,
    ) -> tuple[Dispatch, bool]:
        if idempotency_key:
            cached = self.idempotency_repo.get_idempotency_record(idempotency_key)
            if cached:
                logger.info("Idempotency hit for outward dispatch", extra={"idempotencyKey": idempotency_key})
                return Dispatch(**json.loads(cached.responseBody, parse_float=Decimal)), True

        godown = self.godown_repo.get_godown_by_id(godown_id)
        if not godown:
            raise GodownNotFoundError(godown_id)

        inventory = self.inventory_repo.get_inventory_item(
            godown_id, input_data.commodity, input_data.variety
        )
        available_stock = inventory.quantityKg if inventory else Decimal(0)
        if available_stock < input_data.quantityKg:
            raise InsufficientStockError(
                godown_id,
                input_data.commodity,
                input_data.variety,
                input_data.quantityKg,
                available_stock,
            )

        now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        dispatch_id = f"DSP-{uuid.uuid4().hex[:8].upper()}"
        movement_id = f"MOV-{uuid.uuid4().hex[:8].upper()}"
        sku = format_sku(input_data.commodity, input_data.variety)

        dispatch = Dispatch(
            dispatchId=dispatch_id,
            godownId=godown_id,
            commodity=input_data.commodity,
            variety=input_data.variety,
            sku=sku,
            quantityKg=input_data.quantityKg,
            buyerId=input_data.buyerId,
            vehicleNumber=input_data.vehicleNumber,
            status="PENDING",
            createdAt=now,
        )

        movement = StockMovement(
            movementId=movement_id,
            godownId=godown_id,
            type="DISPATCH",
            commodity=input_data.commodity,
            variety=input_data.variety,
            sku=sku,
            quantityKg=input_data.quantityKg,
            referenceId=dispatch_id,
            timestamp=now,
        )

        idempotency_record: Optional[IdempotencyRecord] = None
        if idempotency_key:
            ttl = int(time.time()) + 86400
            idempotency_record = IdempotencyRecord(
                idempotencyKey=idempotency_key,
                responseCode=202,
                responseBody=serialize_json(dispatch.model_dump(exclude_none=True)),
                createdAt=now,
                ttl=ttl,
            )

        # Atomic DynamoDB write; DynamoDB Streams reliably relays PENDING dispatches to SQS.
        self.inventory_repo.execute_outward_dispatch_transaction(
            dispatch=dispatch,
            movement=movement,
            idempotency_record=idempotency_record,
        )

        metrics.add_metric(name="GrainDispatchedKg", unit=MetricUnit.Count, value=input_data.quantityKg)
        metrics.add_metric(name="DispatchesCreated", unit=MetricUnit.Count, value=1)

        return dispatch, False

    def process_dispatch_job(self, job: DispatchJobMessageSchema) -> None:
        logger.info(
            "Processing async dispatch fulfillment job",
            extra={
                "dispatchId": job.dispatchId,
                "godownId": job.godownId,
                "quantityKg": job.quantityKg,
            },
        )

        dispatch = self.get_dispatch(job.dispatchId)
        if dispatch.status == "PROCESSED":
            logger.info(
                "Dispatch is already processed. Skipping duplicate.",
                extra={"dispatchId": job.dispatchId},
            )
            return

        self._sync_with_external_systems(job)

        processed_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        try:
            self.dispatch_repo.update_dispatch_status(
                job.dispatchId,
                "PROCESSED",
                processed_at,
                expected_status="PENDING",
            )
        except ConcurrencyConflictError:
            latest = self.get_dispatch(job.dispatchId)
            if latest.status == "PROCESSED":
                logger.info(
                    "Concurrent dispatch update detected; already PROCESSED. Skipping duplicate.",
                    extra={"dispatchId": job.dispatchId},
                )
                return
            raise

        metrics.add_metric(name="DispatchesProcessed", unit=MetricUnit.Count, value=1)
        metrics.add_metric(name="DispatchFulfillmentKg", unit=MetricUnit.Count, value=job.quantityKg)

        logger.info(
            "Dispatch fulfillment completed successfully",
            extra={"dispatchId": job.dispatchId, "processedAt": processed_at},
        )

    def _sync_with_external_systems(self, job: DispatchJobMessageSchema) -> None:
        logger.debug(
            "Syncing dispatch with weighbridge system and enterprise ERP",
            extra={"dispatchId": job.dispatchId, "vehicleNumber": job.vehicleNumber},
        )
        time.sleep(0.05)


dispatch_service = DispatchService()
