import { Metrics, MetricUnit } from '@aws-lambda-powertools/metrics';

export const metrics = new Metrics({
  namespace: process.env.POWERTOOLS_METRICS_NAMESPACE || 'GrainOS/Inventory',
  serviceName: process.env.POWERTOOLS_SERVICE_NAME || 'GrainOS-InventoryBackend',
});

export { MetricUnit };
