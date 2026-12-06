"""AWS SAM template & CloudWatch alarms verification (mirrors cloudwatchAlarms.test.ts)."""

from pathlib import Path
import yaml


class _CfnLoader(yaml.SafeLoader):
    pass


for _tag in ("!Ref", "!Sub", "!GetAtt", "!Join", "!If", "!Equals", "!Not", "!And", "!Or"):
    _CfnLoader.add_constructor(_tag, lambda loader, node: {node.tag: loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode) else loader.construct_sequence(node)})


def _load_template() -> tuple[str, dict]:
    template_path = Path(__file__).resolve().parents[2] / "template.yaml"
    raw = template_path.read_text(encoding="utf-8")
    parsed = yaml.load(raw, Loader=_CfnLoader)
    return raw, parsed


class TestSamTemplateAndAlarms:
    def test_sam_header_and_python313_globals(self):
        _, tpl = _load_template()
        assert tpl["AWSTemplateFormatVersion"] == "2010-09-09"
        assert tpl["Transform"] == "AWS::Serverless-2016-10-31"
        fn_globals = tpl["Globals"]["Function"]
        assert fn_globals["Runtime"] == "python3.13"
        assert fn_globals["CodeUri"] == "src/"
        assert fn_globals["PermissionsBoundary"] == {
            "!Sub": "arn:aws:iam::${AWS::AccountId}:policy/GrainOS-LambdaPermissionsBoundary"
        }
        env_vars = fn_globals["Environment"]["Variables"]
        assert env_vars["POWERTOOLS_SERVICE_NAME"] == "GrainOS-InventoryBackend"
        assert env_vars["POWERTOOLS_METRICS_NAMESPACE"] == "GrainOS/Inventory"

    def test_dynamodb_single_table_with_stream_and_ttl(self):
        _, tpl = _load_template()
        table = tpl["Resources"]["InventoryTable"]
        assert table["Type"] == "AWS::DynamoDB::Table"
        props = table["Properties"]
        assert props["StreamSpecification"]["StreamViewType"] == "NEW_AND_OLD_IMAGES"
        assert props["GlobalSecondaryIndexes"][0]["IndexName"] == "GSI1"
        assert props["TimeToLiveSpecification"]["AttributeName"] == "ttl"
        assert props["TimeToLiveSpecification"]["Enabled"] is True
        assert props["PointInTimeRecoverySpecification"]["PointInTimeRecoveryEnabled"] is False
        assert tpl["Resources"]["GrainOSApi"]["Properties"]["TracingEnabled"] is False

    def test_sqs_dispatch_queue_with_dlq_redrive(self):
        _, tpl = _load_template()
        resources = tpl["Resources"]
        assert resources["DispatchQueue"]["Type"] == "AWS::SQS::Queue"
        assert resources["DispatchDLQ"]["Type"] == "AWS::SQS::Queue"
        redrive = resources["DispatchQueue"]["Properties"]["RedrivePolicy"]
        assert redrive["maxReceiveCount"] == 3

    def test_cloudwatch_alarm_for_lambda_errors(self):
        _, tpl = _load_template()
        resources = tpl["Resources"]
        all_lambda_ids = {
            name for name, res in resources.items() if res.get("Type") == "AWS::Serverless::Function"
        }
        assert len(all_lambda_ids) == 12

        covered_functions: list[str] = []
        for alarm_name in ("LambdaErrorsAlarm", "LambdaErrorsSecondaryAlarm"):
            alarm = resources[alarm_name]
            assert alarm["Type"] == "AWS::CloudWatch::Alarm"
            metrics = alarm["Properties"]["Metrics"]
            assert len(metrics) <= 10, f"{alarm_name} exceeds CloudWatch 10-metric limit: {len(metrics)}"
            assert metrics[0]["Id"] == "total_errors"
            assert metrics[0]["ReturnData"] is True
            assert "SEARCH(" not in metrics[0]["Expression"]
            metric_stats = [m for m in metrics if "MetricStat" in m]
            assert len(metric_stats) == 6
            for stat in metric_stats:
                metric = stat["MetricStat"]["Metric"]
                assert metric["Namespace"] == "AWS/Lambda"
                assert metric["MetricName"] == "Errors"
                assert metric["Dimensions"][0]["Name"] == "FunctionName"
                covered_functions.append(metric["Dimensions"][0]["Value"]["!Ref"])

        assert len(covered_functions) == 12
        assert len(set(covered_functions)) == 12
        assert set(covered_functions) == all_lambda_ids

    def test_least_privilege_env_vars_and_iam(self):
        _, tpl = _load_template()
        resources = tpl["Resources"]
        assert "Environment" not in resources["HealthFunction"]["Properties"]
        assert "Policies" not in resources["HealthFunction"]["Properties"]
        assert "DISPATCH_QUEUE_URL" not in resources["CreateDispatchFunction"]["Properties"]["Environment"]["Variables"]
        assert "DISPATCH_QUEUE_URL" in resources["StreamProcessorFunction"]["Properties"]["Environment"]["Variables"]

    def test_cloudwatch_alarms_for_dynamodb_throttling(self):
        _, tpl = _load_template()
        read_alarm = tpl["Resources"]["DynamoDBReadThrottleAlarm"]
        write_alarm = tpl["Resources"]["DynamoDBWriteThrottleAlarm"]
        assert read_alarm["Properties"]["Namespace"] == "AWS/DynamoDB"
        assert read_alarm["Properties"]["MetricName"] == "ReadThrottleEvents"
        assert write_alarm["Properties"]["Namespace"] == "AWS/DynamoDB"
        assert write_alarm["Properties"]["MetricName"] == "WriteThrottleEvents"

    def test_cloudwatch_alarm_for_sqs_dlq(self):
        _, tpl = _load_template()
        alarm = tpl["Resources"]["DispatchDLQAlarm"]
        assert alarm["Properties"]["Namespace"] == "AWS/SQS"
        assert alarm["Properties"]["MetricName"] == "ApproximateNumberOfMessagesVisible"

        stream_dlq_alarm = tpl["Resources"]["StreamDLQAlarm"]
        assert stream_dlq_alarm["Properties"]["Namespace"] == "AWS/SQS"
        assert stream_dlq_alarm["Properties"]["MetricName"] == "ApproximateNumberOfMessagesVisible"

    def test_stream_processor_on_failure_dlq_and_partial_batch(self):
        _, tpl = _load_template()
        resources = tpl["Resources"]
        assert resources["StreamDLQ"]["Type"] == "AWS::SQS::Queue"
        stream_fn = resources["StreamProcessorFunction"]["Properties"]
        esm = stream_fn["Events"]["DynamoDBStreamEvent"]["Properties"]
        assert esm["FunctionResponseTypes"] == ["ReportBatchItemFailures"]
        assert "OnFailure" in esm["DestinationConfig"]
        statements = stream_fn["Policies"][0]["Statement"]
        sqs_stmt = [s for s in statements if "sqs:SendMessage" in s["Action"]][0]
        assert len(sqs_stmt["Resource"]) == 2

    def test_cognito_authorizer_protects_all_api_endpoints(self):
        _, tpl = _load_template()
        resources = tpl["Resources"]
        pool = resources["CognitoUserPool"]
        assert pool["Type"] == "AWS::Cognito::UserPool"
        assert pool["Properties"]["AdminCreateUserConfig"]["AllowAdminCreateUserOnly"] is True

        client = resources["CognitoUserPoolClient"]
        assert client["Type"] == "AWS::Cognito::UserPoolClient"
        assert client["Properties"]["GenerateSecret"] is False
        assert client["Properties"]["ExplicitAuthFlows"] == ["ALLOW_ADMIN_USER_PASSWORD_AUTH"]

        api_auth = resources["GrainOSApi"]["Properties"]["Auth"]
        assert api_auth["DefaultAuthorizer"] == "CognitoAuthorizer"
        assert api_auth["AddDefaultAuthorizerToCorsPreflight"] is False
        assert "CognitoAuthorizer" in api_auth["Authorizers"]

        for name, res in resources.items():
            if res.get("Type") == "AWS::Serverless::Function":
                for evt in (res["Properties"].get("Events") or {}).values():
                    if evt.get("Type") == "Api":
                        assert evt["Properties"].get("Auth", {}).get("Authorizer") != "NONE", (
                            f"Unauthenticated endpoint found in {name}"
                        )

        outputs = tpl["Outputs"]
        assert "CognitoUserPoolId" in outputs
        assert "CognitoUserPoolClientId" in outputs

    def test_outputs_and_python_handlers_exist(self):
        _, tpl = _load_template()
        outputs = tpl["Outputs"]
        for key in (
            "LambdaErrorsAlarmArn",
            "LambdaErrorsSecondaryAlarmArn",
            "DynamoDBReadThrottleAlarmArn",
            "DynamoDBWriteThrottleAlarmArn",
            "DispatchDLQAlarmArn",
            "InventoryTableStreamArn",
            "DispatchQueueUrl",
        ):
            assert key in outputs

        src_dir = Path(__file__).resolve().parents[2] / "src"
        for name, res in tpl["Resources"].items():
            if res.get("Type") == "AWS::Serverless::Function":
                handler_ref = res["Properties"]["Handler"]
                module_path = handler_ref.rsplit(".", 1)[0].replace(".", "/") + ".py"
                assert (src_dir / module_path).exists(), f"Missing handler for {name}: {module_path}"
