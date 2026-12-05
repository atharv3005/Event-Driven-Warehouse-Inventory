"""GET /health Lambda handler."""

import sys
import time
from typing import Any
from utils.logger import logger
from utils.response import ok

_START_TIME = time.monotonic()


@logger.inject_lambda_context(clear_state=True)
def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    return ok(
        {
            "service": "GrainOS-WarehouseInventoryBackend",
            "status": "HEALTHY",
            "version": "1.0.0",
            "uptimeSeconds": round(time.monotonic() - _START_TIME, 3),
            "pythonVersion": sys.version.split()[0],
        }
    )
