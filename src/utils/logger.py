"""AWS Lambda Powertools structured logger."""

import os
from aws_lambda_powertools import Logger

logger = Logger(
    service=os.environ.get("POWERTOOLS_SERVICE_NAME", "GrainOS-InventoryBackend"),
    level=os.environ.get("LOG_LEVEL", "INFO"),
)
