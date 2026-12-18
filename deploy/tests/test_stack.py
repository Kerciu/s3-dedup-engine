"""Assertion tests on the synthesised CloudFormation template.

Synthesis runs fully offline: bundling is skipped, the gateway-fn asset is a
dummy `bootstrap` in a temporary directory, the container image is only staged
(never built) and the stack does no lookups. Nothing is deployed.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from aws_cdk import App
from aws_cdk.assertions import Match, Template
from cdk_nag import AwsSolutionsChecks, ServerlessChecks

from dedup_stack import DedupStack, build_app, config
from dedup_stack.config import ConfigError

DEPLOY_DIR = Path(__file__).resolve().parent.parent
TEST_EMAIL = "test@example.com"
TAG = {"Key": config.PROJECT_TAG_KEY, "Value": config.PROJECT_TAG_VALUE}


def _context(tmp: Path, **extra: Any) -> dict[str, Any]:
    cdk_json = json.loads((DEPLOY_DIR / "cdk.json").read_text(encoding="utf-8"))
    asset = tmp / "gateway-fn"
    asset.mkdir(exist_ok=True)
    (asset / "bootstrap").write_bytes(b"#!/bin/sh\n# placeholder, never executed\n")
    return {
        **cdk_json.get("context", {}),
        "aws:cdk:bundling-stacks": [],
        "budgetEmail": TEST_EMAIL,
        "budgetLimitUsd": "10",
        "gatewayAssetPath": str(asset),
        **extra,
    }


def _synth(tmp: Path, **extra: Any) -> tuple[App, DedupStack, Template]:
    app, stack = build_app(_context(tmp, **extra), outdir=str(tmp / "cdk.out"))
    return app, stack, Template.from_stack(stack)


@pytest.fixture(scope="module")
def synth(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[tuple[App, DedupStack, Template]]:
    yield _synth(tmp_path_factory.mktemp("default"))


@pytest.fixture(scope="module")
def template(synth: tuple[App, DedupStack, Template]) -> Template:
    return synth[2]


@pytest.fixture(scope="module")
def stack(synth: tuple[App, DedupStack, Template]) -> DedupStack:
    return synth[1]


def _resources(template: Template, cfn_type: str) -> dict[str, Any]:
    return template.find_resources(cfn_type)


def _logical_id(stack: DedupStack, construct: Any) -> str:
    return stack.get_logical_id(construct.node.default_child)


def _flatten(value: Any) -> str:
    """Render an intrinsic (Fn::Join/GetAtt/Ref) as a readable string."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        if "Fn::Join" in value:
            sep, parts = value["Fn::Join"]
            return sep.join(_flatten(p) for p in parts)
        if "Fn::GetAtt" in value:
            return "<{}.{}>".format(*value["Fn::GetAtt"])
        if "Ref" in value:
            return f"<{value['Ref']}>"
    return json.dumps(value, sort_keys=True)


def _statements(template: Template, role_id: str) -> list[dict[str, Any]]:
    statements: list[dict[str, Any]] = []
    for policy in _resources(template, "AWS::IAM::Policy").values():
        roles = policy["Properties"].get("Roles", [])
        if {"Ref": role_id} in roles:
            statements.extend(policy["Properties"]["PolicyDocument"]["Statement"])
    return statements


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _actions(statements: list[dict[str, Any]]) -> set[str]:
    return {a for s in statements for a in _as_list(s["Action"])}


# --- budget, tags --------------------------------------------------------------


def test_budget_monthly_cost_with_email_subscriber(template: Template) -> None:
    template.resource_count_is("AWS::Budgets::Budget", 1)
    template.has_resource_properties(
        "AWS::Budgets::Budget",
        {
            "Budget": {
                "BudgetType": "COST",
                "TimeUnit": "MONTHLY",
                "BudgetLimit": {"Amount": 10, "Unit": "USD"},
            },
            "NotificationsWithSubscribers": Match.array_with(
                [
                    Match.object_like(
                        {
                            "Subscribers": [
                                {"SubscriptionType": "EMAIL", "Address": TEST_EMAIL}
                            ]
                        }
                    )
                ]
            ),
        },
    )


@pytest.mark.parametrize("missing", ["budgetEmail", "budgetLimitUsd"])
def test_synth_fails_without_budget_context(tmp_path: Path, missing: str) -> None:
    context = _context(tmp_path)
    del context[missing]
    with pytest.raises(ConfigError, match=missing):
        build_app(context, outdir=str(tmp_path / "cdk.out"))


def test_invalid_budget_email_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="budgetEmail"):
        build_app(_context(tmp_path, budgetEmail="not-an-email"))


def test_synth_fails_without_gateway_binary(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ConfigError, match="build_gateway.sh"):
        build_app(_context(tmp_path, gatewayAssetPath=str(empty)))


TAGGED_TYPES = [
    "AWS::S3::Bucket",
    "AWS::DynamoDB::Table",
    "AWS::SQS::Queue",
    "AWS::Lambda::Function",
    "AWS::Lambda::EventSourceMapping",
    "AWS::IAM::Role",
    "AWS::Logs::LogGroup",
    "AWS::RDS::DBCluster",
    "AWS::RDS::DBInstance",
    "AWS::EC2::VPC",
    "AWS::EC2::Subnet",
    "AWS::SecretsManager::Secret",
    "AWS::SNS::Topic",
    "AWS::CloudWatch::Alarm",
]


def test_project_tag_on_every_taggable_resource(template: Template) -> None:
    resources = template.to_json()["Resources"]
    for cfn_type in TAGGED_TYPES:
        assert any(r["Type"] == cfn_type for r in resources.values()), cfn_type
    untagged = [
        logical_id
        for logical_id, r in resources.items()
        if r["Type"] in TAGGED_TYPES and TAG not in r["Properties"].get("Tags", [])
    ]
    assert untagged == []
    budget = next(iter(_resources(template, "AWS::Budgets::Budget").values()))
    assert TAG in budget["Properties"]["ResourceTags"]


# --- network and database --------------------------------------------------------


def test_no_nat_gateway_and_no_vpc_endpoints(template: Template) -> None:
    template.resource_count_is("AWS::EC2::NatGateway", 0)
    template.resource_count_is("AWS::EC2::VPCEndpoint", 0)
    template.resource_count_is("AWS::EC2::InternetGateway", 0)
    template.resource_count_is("AWS::EC2::EIP", 0)
    subnets = _resources(template, "AWS::EC2::Subnet")
    assert len(subnets) == 2
    for subnet in subnets.values():
        assert subnet["Properties"]["MapPublicIpOnLaunch"] is False
    routes = _resources(template, "AWS::EC2::Route")
    assert routes == {}


def _engine_ok(version: str) -> bool:
    major, minor = (int(p) for p in version.split(".")[:2])
    floor = {16: 8, 17: 4}
    return major > 17 or (major in floor and minor >= floor[major])


def test_aurora_serverless_v2_scale_to_zero_with_data_api(template: Template) -> None:
    clusters = _resources(template, "AWS::RDS::DBCluster")
    assert len(clusters) == 1
    cluster = next(iter(clusters.values()))
    props = cluster["Properties"]
    assert props["Engine"] == "aurora-postgresql"
    assert _engine_ok(props["EngineVersion"]), props["EngineVersion"]
    assert props["ServerlessV2ScalingConfiguration"] == {
        "MinCapacity": 0,
        "MaxCapacity": 2,
        "SecondsUntilAutoPause": 300,
    }
    assert props["EnableHttpEndpoint"] is True
    assert props["StorageEncrypted"] is True
    assert props["DeletionProtection"] is False
    assert cluster["DeletionPolicy"] == "Delete"
    assert "MasterUserPassword" in props  # generated in Secrets Manager
    template.has_resource_properties(
        "AWS::RDS::DBInstance",
        {"DBInstanceClass": "db.serverless", "Engine": "aurora-postgresql"},
    )
    template.resource_count_is("AWS::SecretsManager::Secret", 1)


@pytest.mark.parametrize(
    ("version", "ok"),
    [("16.6", False), ("16.8", True), ("17.2", False), ("17.4", True), ("17.9", True)],
)
def test_engine_floor_helper(version: str, ok: bool) -> None:
    assert _engine_ok(version) is ok


# --- queues, event source mappings -----------------------------------------------


def _function_timeout(template: Template, function_ref: Any) -> int:
    functions = _resources(template, "AWS::Lambda::Function")
    return int(functions[function_ref["Ref"]]["Properties"]["Timeout"])


def test_three_queues_with_dlqs(template: Template, stack: DedupStack) -> None:
    queues = _resources(template, "AWS::SQS::Queue")
    assert len(queues) == 6
    for work in (stack.incoming, stack.semantic, stack.results):
        source = queues[_logical_id(stack, work.queue)]["Properties"]
        dlq_id = _logical_id(stack, work.dlq)
        dlq = queues[dlq_id]["Properties"]
        assert source["RedrivePolicy"] == {
            "deadLetterTargetArn": {"Fn::GetAtt": [dlq_id, "Arn"]},
            "maxReceiveCount": 5,
        }
        assert source["MessageRetentionPeriod"] == 4 * 86400
        assert dlq["MessageRetentionPeriod"] == 14 * 86400
        assert dlq["MessageRetentionPeriod"] > source["MessageRetentionPeriod"]
        assert source["SqsManagedSseEnabled"] is True


def test_visibility_is_six_times_consumer_timeout(
    template: Template, stack: DedupStack
) -> None:
    queues = _resources(template, "AWS::SQS::Queue")
    mappings = _resources(template, "AWS::Lambda::EventSourceMapping").values()
    seen = set()
    for mapping in mappings:
        queue_id = mapping["Properties"]["EventSourceArn"]["Fn::GetAtt"][0]
        timeout = _function_timeout(template, mapping["Properties"]["FunctionName"])
        visibility = queues[queue_id]["Properties"]["VisibilityTimeout"]
        assert visibility == 6 * timeout
        seen.add(queue_id)
    assert seen == {
        _logical_id(stack, w.queue)
        for w in (stack.incoming, stack.semantic, stack.results)
    }
    assert (
        queues[_logical_id(stack, stack.incoming.queue)]["Properties"][
            "VisibilityTimeout"
        ]
        == 360
    )
    assert (
        queues[_logical_id(stack, stack.semantic.queue)]["Properties"][
            "VisibilityTimeout"
        ]
        == 1080
    )


def test_retry_budget_exceeds_idempotency_lease(
    template: Template, stack: DedupStack
) -> None:
    incoming = _resources(template, "AWS::SQS::Queue")[
        _logical_id(stack, stack.incoming.queue)
    ]["Properties"]
    gateway = _resources(template, "AWS::Lambda::Function")[
        _logical_id(stack, stack.gateway.function)
    ]["Properties"]
    lease = int(gateway["Environment"]["Variables"]["IDEMPOTENCY_LEASE_SECONDS"])
    assert lease == 300
    retry_window = (
        incoming["RedrivePolicy"]["maxReceiveCount"] * incoming["VisibilityTimeout"]
    )
    assert retry_window > lease


def test_event_source_mappings(template: Template, stack: DedupStack) -> None:
    mappings = _resources(template, "AWS::Lambda::EventSourceMapping")
    assert len(mappings) == 3
    expected = {
        _logical_id(stack, stack.incoming.queue): (stack.gateway.function, 10, 10),
        _logical_id(stack, stack.results.queue): (stack.gateway.function, 10, 10),
        _logical_id(stack, stack.semantic.queue): (stack.ai_worker.function, 1, 2),
    }
    for mapping in mappings.values():
        props = mapping["Properties"]
        function, batch, concurrency = expected.pop(
            props["EventSourceArn"]["Fn::GetAtt"][0]
        )
        assert props["FunctionName"] == {"Ref": _logical_id(stack, function)}
        assert props["FunctionResponseTypes"] == ["ReportBatchItemFailures"]
        assert props["ScalingConfig"] == {"MaximumConcurrency": concurrency}
        assert props["BatchSize"] == batch
        assert "MaximumBatchingWindowInSeconds" not in props
    assert expected == {}


# --- storage -------------------------------------------------------------------


def test_bucket_notifies_incoming_prefix_only(
    template: Template, stack: DedupStack
) -> None:
    notifications = _resources(template, "Custom::S3BucketNotifications")
    assert len(notifications) == 1
    config_ = next(iter(notifications.values()))["Properties"][
        "NotificationConfiguration"
    ]
    assert set(config_) == {"QueueConfigurations"}
    assert config_["QueueConfigurations"] == [
        {
            "Events": ["s3:ObjectCreated:*"],
            "Filter": {
                "Key": {"FilterRules": [{"Name": "prefix", "Value": "incoming/"}]}
            },
            "QueueArn": {
                "Fn::GetAtt": [_logical_id(stack, stack.incoming.queue), "Arn"]
            },
        }
    ]
    rendered = json.dumps(config_)
    assert "payloads/" not in rendered and "metadata/" not in rendered


def test_bucket_is_private_encrypted_and_tls_only(template: Template) -> None:
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "BlockPublicPolicy": True,
                "IgnorePublicAcls": True,
                "RestrictPublicBuckets": True,
            },
            "BucketEncryption": {
                "ServerSideEncryptionConfiguration": [
                    {"ServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}
                ]
            },
        },
    )
    template.has_resource_properties(
        "AWS::S3::BucketPolicy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Effect": "Deny",
                                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
                            }
                        )
                    ]
                )
            }
        },
    )


def test_incoming_lifecycle_outlives_dlq(template: Template) -> None:
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "LifecycleConfiguration": {
                "Rules": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Prefix": "incoming/",
                                "ExpirationInDays": 15,
                                "Status": "Enabled",
                            }
                        )
                    ]
                )
            }
        },
    )
    assert config.INCOMING_EXPIRATION_DAYS > config.DLQ_RETENTION_DAYS


def test_dynamodb_on_demand_with_ttl(template: Template) -> None:
    template.resource_count_is("AWS::DynamoDB::Table", 1)
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "BillingMode": "PAY_PER_REQUEST",
            "TimeToLiveSpecification": {"AttributeName": "ExpiresAt", "Enabled": True},
            "KeySchema": [
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            "AttributeDefinitions": Match.array_with(
                [
                    {"AttributeName": "PK", "AttributeType": "S"},
                    {"AttributeName": "SK", "AttributeType": "S"},
                ]
            ),
        },
    )


# --- functions --------------------------------------------------------------------


def test_log_groups_retain_14_days(template: Template, stack: DedupStack) -> None:
    groups = _resources(template, "AWS::Logs::LogGroup")
    assert len(groups) == 2
    for group in groups.values():
        assert group["Properties"]["RetentionInDays"] == 14
    functions = _resources(template, "AWS::Lambda::Function")
    for fn in (stack.gateway, stack.ai_worker):
        props = functions[_logical_id(stack, fn.function)]["Properties"]
        assert props["LoggingConfig"]["LogGroup"] == {
            "Ref": _logical_id(stack, fn.log_group)
        }


def test_gateway_fn_runtime(template: Template, stack: DedupStack) -> None:
    props = _resources(template, "AWS::Lambda::Function")[
        _logical_id(stack, stack.gateway.function)
    ]["Properties"]
    assert props["Runtime"] == "provided.al2023"
    assert props["Architectures"] == ["arm64"]
    assert props["Handler"] == "bootstrap"
    assert props["Timeout"] == 60
    assert props["MemorySize"] == 512
    assert set(props["Environment"]["Variables"]) == {
        "DEDUP_BUCKET",
        "METADATA_TABLE",
        "SEMANTIC_QUEUE_URL",
        "INCOMING_QUEUE_ARN",
        "RESULTS_QUEUE_ARN",
        "DEDUP_THRESHOLD",
        "IDEMPOTENCY_LEASE_SECONDS",
    }
    assert props["Environment"]["Variables"]["DEDUP_THRESHOLD"] == "0.60"


def test_ai_worker_fn_container_image(template: Template, stack: DedupStack) -> None:
    props = _resources(template, "AWS::Lambda::Function")[
        _logical_id(stack, stack.ai_worker.function)
    ]["Properties"]
    assert props["PackageType"] == "Image"
    assert "ImageUri" in props["Code"]
    assert props["Architectures"] == ["x86_64"]
    assert props["Timeout"] == 180
    assert props["MemorySize"] == 3008
    assert "SnapStart" not in props
    env = props["Environment"]["Variables"]
    assert env["AI_WORKER_TORCH_THREADS"] == "2"
    assert env["DB_NAME"] == config.DB_NAME
    assert {"DB_CLUSTER_ARN", "DB_SECRET_ARN", "RESULTS_QUEUE_URL"} <= set(env)


def test_context_overrides_and_snap_start_opt_in(tmp_path: Path) -> None:
    _, stack, template = _synth(
        tmp_path,
        snapStart="true",
        auroraMaxAcu="4",
        aiWorkerMemoryMb="4096",
        semanticMaxConcurrency="3",
    )
    worker = _resources(template, "AWS::Lambda::Function")[
        _logical_id(stack, stack.ai_worker.function)
    ]["Properties"]
    assert worker["SnapStart"] == {"ApplyOn": "PublishedVersions"}
    assert worker["MemorySize"] == 4096
    template.has_resource_properties("AWS::Lambda::Alias", {"Name": "live"})
    template.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {
            "BatchSize": 1,
            "ScalingConfig": {"MaximumConcurrency": 3},
            # SnapStart only applies to versions: the mapping targets the alias.
            "FunctionName": Match.object_like({"Fn::Join": Match.any_value()}),
        },
    )
    template.has_resource_properties(
        "AWS::RDS::DBCluster",
        {"ServerlessV2ScalingConfiguration": Match.object_like({"MaxCapacity": 4})},
    )


# --- IAM ------------------------------------------------------------------------


def _role_ids(stack: DedupStack) -> tuple[str, str]:
    return _logical_id(stack, stack.gateway.role), _logical_id(
        stack, stack.ai_worker.role
    )


def test_functions_have_separate_roles(template: Template, stack: DedupStack) -> None:
    gateway_role, worker_role = _role_ids(stack)
    assert gateway_role != worker_role
    functions = _resources(template, "AWS::Lambda::Function")
    assert functions[_logical_id(stack, stack.gateway.function)]["Properties"][
        "Role"
    ] == {"Fn::GetAtt": [gateway_role, "Arn"]}
    assert functions[_logical_id(stack, stack.ai_worker.function)]["Properties"][
        "Role"
    ] == {"Fn::GetAtt": [worker_role, "Arn"]}
    roles = _resources(template, "AWS::IAM::Role")
    for role_id in (gateway_role, worker_role):
        assert "ManagedPolicyArns" not in roles[role_id]["Properties"]

    gateway = _actions(_statements(template, gateway_role))
    worker = _actions(_statements(template, worker_role))
    assert {
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
        "dynamodb:Query",
        "s3:PutObject",
        "s3:DeleteObject",
        "sqs:SendMessage",
        "sqs:ReceiveMessage",
    } <= gateway
    assert not any(a.startswith(("rds-data:", "secretsmanager:")) for a in gateway)
    bucket_id = _logical_id(stack, stack.storage.bucket)
    gateway_reads = {
        _flatten(resource)
        for s in _statements(template, gateway_role)
        if "s3:GetObject" in _as_list(s["Action"])
        for resource in _as_list(s["Resource"])
    }
    assert gateway_reads == {f"<{bucket_id}.Arn>/{config.INCOMING_PREFIX}*"}
    assert {
        "rds-data:ExecuteStatement",
        "rds-data:BeginTransaction",
        "secretsmanager:GetSecretValue",
        "s3:GetObject",
        "sqs:SendMessage",
        "sqs:ReceiveMessage",
    } <= worker
    assert not any(a.startswith("dynamodb:") for a in worker)
    assert not {"s3:PutObject", "s3:DeleteObject"} & worker


def test_send_message_targets(template: Template, stack: DedupStack) -> None:
    gateway_role, worker_role = _role_ids(stack)
    for role_id, queue in (
        (gateway_role, stack.semantic.queue),
        (worker_role, stack.results.queue),
    ):
        targets = [
            s["Resource"]
            for s in _statements(template, role_id)
            if "sqs:SendMessage" in _as_list(s["Action"])
        ]
        assert targets == [{"Fn::GetAtt": [_logical_id(stack, queue), "Arn"]}]


def test_roles_have_no_wildcards_beyond_object_prefixes(
    template: Template, stack: DedupStack
) -> None:
    bucket_id = _logical_id(stack, stack.storage.bucket)
    allowed = {
        f"<{bucket_id}.Arn>/{prefix}*"
        for prefix in (
            config.INCOMING_PREFIX,
            config.PAYLOADS_PREFIX,
            config.METADATA_PREFIX,
        )
    }
    for role_id in _role_ids(stack):
        statements = _statements(template, role_id)
        assert statements
        for statement in statements:
            assert statement["Effect"] == "Allow"
            for action in _as_list(statement["Action"]):
                assert "*" not in action, (role_id, action)
            for resource in _as_list(statement["Resource"]):
                rendered = _flatten(resource)
                assert rendered != "*", (role_id, statement)
                if "*" in rendered:
                    assert rendered in allowed, (role_id, rendered)


# --- alarms and cdk-nag -----------------------------------------------------------


def test_dlq_alarms_notify_email_topic(template: Template, stack: DedupStack) -> None:
    alarms = _resources(template, "AWS::CloudWatch::Alarm")
    assert len(alarms) == 3
    topic_id = _logical_id(stack, stack.monitoring.alarm_topic)
    dlq_ids = {
        _logical_id(stack, w.dlq)
        for w in (stack.incoming, stack.semantic, stack.results)
    }
    alarmed = set()
    for alarm in alarms.values():
        props = alarm["Properties"]
        assert props["Namespace"] == "AWS/SQS"
        assert props["MetricName"] == "ApproximateNumberOfMessagesVisible"
        assert props["Threshold"] == 1
        assert props["ComparisonOperator"] == "GreaterThanOrEqualToThreshold"
        assert props["AlarmActions"] == [{"Ref": topic_id}]
        (dimension,) = props["Dimensions"]
        alarmed.add(dimension["Value"]["Fn::GetAtt"][0])
    assert alarmed == dlq_ids
    template.has_resource_properties(
        "AWS::SNS::Subscription",
        {"Protocol": "email", "Endpoint": TEST_EMAIL, "TopicArn": {"Ref": topic_id}},
    )


@pytest.mark.parametrize("pack", [AwsSolutionsChecks, ServerlessChecks])
def test_cdk_nag_has_no_unacknowledged_findings(
    synth: tuple[App, DedupStack, Template], pack: type
) -> None:
    app = synth[0]
    report = pack().validate_scope(app)
    findings = [
        (v.rule_name, [r.construct_path for r in v.violating_resources])
        for v in report.violations
    ]
    assert findings == []
    assert report.success is True
