import * as fs from 'fs';
import * as path from 'path';

describe('AWS SAM Infrastructure as Code & CloudWatch Alarms Verification', () => {
  let templateContent: string;

  beforeAll(() => {
    const templatePath = path.resolve(process.cwd(), 'template.yaml');
    templateContent = fs.readFileSync(templatePath, 'utf-8');
  });

  it('should define AWS SAM Header and Globals correctly', () => {
    expect(templateContent).toContain("AWSTemplateFormatVersion: '2010-09-09'");
    expect(templateContent).toContain('Transform: AWS::Serverless-2016-10-31');
    expect(templateContent).toContain('POWERTOOLS_SERVICE_NAME: GrainOS-InventoryBackend');
    expect(templateContent).toContain('POWERTOOLS_METRICS_NAMESPACE: GrainOS/Inventory');
  });

  it('should define DynamoDB single-table with Stream and TTL enabled', () => {
    expect(templateContent).toContain('InventoryTable:');
    expect(templateContent).toContain('Type: AWS::DynamoDB::Table');
    expect(templateContent).toContain('StreamViewType: NEW_AND_OLD_IMAGES');
    expect(templateContent).toContain('IndexName: GSI1');
    expect(templateContent).toContain('AttributeName: ttl');
  });

  it('should define SQS DispatchQueue with RedrivePolicy and DispatchDLQ', () => {
    expect(templateContent).toContain('DispatchQueue:');
    expect(templateContent).toContain('Type: AWS::SQS::Queue');
    expect(templateContent).toContain('DispatchDLQ:');
    expect(templateContent).toContain('deadLetterTargetArn: !GetAtt DispatchDLQ.Arn');
    expect(templateContent).toContain('maxReceiveCount: 3');
  });

  it('should define CloudWatch Alarm for Lambda invocation errors', () => {
    expect(templateContent).toContain('LambdaErrorsAlarm:');
    expect(templateContent).toContain('Type: AWS::CloudWatch::Alarm');
    expect(templateContent).toContain('Namespace: AWS/Lambda');
    expect(templateContent).toContain('MetricName: Errors');
    expect(templateContent).toContain('Statistic: Sum');
  });

  it('should define CloudWatch Alarms for DynamoDB Read and Write Throttling', () => {
    expect(templateContent).toContain('DynamoDBReadThrottleAlarm:');
    expect(templateContent).toContain('Namespace: AWS/DynamoDB');
    expect(templateContent).toContain('MetricName: ReadThrottleEvents');

    expect(templateContent).toContain('DynamoDBWriteThrottleAlarm:');
    expect(templateContent).toContain('Namespace: AWS/DynamoDB');
    expect(templateContent).toContain('MetricName: WriteThrottleEvents');
  });

  it('should define CloudWatch Alarm for SQS DLQ Messages', () => {
    expect(templateContent).toContain('DispatchDLQAlarm:');
    expect(templateContent).toContain('Namespace: AWS/SQS');
    expect(templateContent).toContain('MetricName: ApproximateNumberOfMessagesVisible');
  });

  it('should export all critical resource and alarm ARNs in Outputs', () => {
    expect(templateContent).toContain('LambdaErrorsAlarmArn:');
    expect(templateContent).toContain('DynamoDBReadThrottleAlarmArn:');
    expect(templateContent).toContain('DynamoDBWriteThrottleAlarmArn:');
    expect(templateContent).toContain('DispatchDLQAlarmArn:');
    expect(templateContent).toContain('InventoryTableStreamArn:');
    expect(templateContent).toContain('DispatchQueueUrl:');
  });
});
