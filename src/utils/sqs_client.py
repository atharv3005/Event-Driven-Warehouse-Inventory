"""Amazon SQS client helper."""

import os
from typing import Any
import boto3


def get_region() -> str:
    return os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "ap-southeast-2"


def get_dispatch_queue_url() -> str:
    return os.environ.get("DISPATCH_QUEUE_URL", "")


def get_sqs_client() -> Any:
    return boto3.client("sqs", region_name=get_region())
