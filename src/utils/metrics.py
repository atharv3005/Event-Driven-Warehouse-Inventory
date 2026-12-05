"""AWS Lambda Powertools EMF metrics."""

import os
from aws_lambda_powertools import Metrics
from aws_lambda_powertools.metrics import MetricUnit

metrics = Metrics(
    namespace=os.environ.get("POWERTOOLS_METRICS_NAMESPACE", "GrainOS/Inventory"),
    service=os.environ.get("POWERTOOLS_SERVICE_NAME", "GrainOS-InventoryBackend"),
)


def flush_metrics() -> None:
    """Flush stored metrics only when at least one metric was recorded."""
    if metrics.metric_set:
        metrics.flush_metrics()


__all__ = ["metrics", "MetricUnit", "flush_metrics"]
