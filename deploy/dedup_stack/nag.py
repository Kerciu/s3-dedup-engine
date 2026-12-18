"""cdk-nag acknowledgements, each with the reason it is accepted in this PoC.

Every finding the AwsSolutions and Serverless packs raise on this stack is
either fixed in the construct code or acknowledged here, on the narrowest
construct and, for IAM5, the exact wildcard (``Rule[Finding]``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from aws_cdk import Acknowledgment, CfnElement, Validations
from constructs import IConstruct

from dedup_stack import config

if TYPE_CHECKING:
    from dedup_stack.stack import DedupStack

# Logical id prefix of the singleton custom resource CDK adds for S3 bucket
# notifications (the suffix is a fixed hash inside aws-cdk-lib).
NOTIFICATIONS_HANDLER_PREFIX = "BucketNotificationsHandler"


def _ack(scope: IConstruct, rule: str, reason: str) -> None:
    Validations.of(scope).acknowledge(Acknowledgment(id=rule, reason=reason))


def _bucket_prefix_finding(stack: DedupStack, prefix: str) -> str:
    cfn_bucket = cast(CfnElement, stack.storage.bucket.node.default_child)
    bucket_id = stack.get_logical_id(cfn_bucket)
    return f"AwsSolutions-IAM5[Resource::<{bucket_id}.Arn>/{prefix}*]"


def acknowledge_findings(stack: DedupStack) -> None:
    _ack(
        stack.storage.bucket,
        "AwsSolutions-S1",
        "PoC bucket: server access logs would need a second bucket and add cost; "
        "object-level auditing would use CloudTrail data events in production.",
    )
    _ack(
        stack.database.vpc,
        "AwsSolutions-VPC7",
        "The VPC holds only the Aurora cluster in isolated subnets with no route "
        "out; the functions reach it through the Data API, so there is no VPC "
        "traffic worth flow logs in a thesis PoC.",
    )
    _ack(
        stack.database.cluster,
        "AwsSolutions-RDS10",
        "Thesis stack meant to be destroyed after a test run: deletion protection "
        "is off on purpose (no data of value is stored).",
    )
    _ack(
        stack.database.cluster,
        "AwsSolutions-SMG4",
        "Rotation needs a rotation Lambda with a network path to the cluster (NAT "
        "or VPC endpoints), which this design excludes; the Data API reads the "
        "secret on each call, so rotation can be added later without code changes.",
    )

    for prefix, holders in (
        (config.INCOMING_PREFIX, (stack.gateway.role, stack.ai_worker.role)),
        (config.PAYLOADS_PREFIX, (stack.gateway.role,)),
        (config.METADATA_PREFIX, (stack.gateway.role,)),
    ):
        for role in holders:
            _ack(
                role,
                _bucket_prefix_finding(stack, prefix),
                f"Object keys are not known in advance; access is limited to the "
                f"{prefix} prefix of the stack's own bucket.",
            )

    for work_queue in (stack.incoming, stack.semantic, stack.results):
        _ack(
            work_queue.dlq,
            "Serverless-SQSRedrivePolicy",
            "This queue is itself the dead-letter queue (terminal, 14-day "
            "retention, alarmed); it has no further redrive target.",
        )
    for fn in (stack.gateway.function, stack.ai_worker.function):
        _ack(
            fn,
            "Serverless-LambdaDLQ",
            "The function is invoked synchronously by SQS event source mappings; "
            "failed messages go to the source queue's DLQ (maxReceiveCount 5), so "
            "an async-invocation DLQ would never be used.",
        )
        _ack(
            fn,
            "Serverless-LambdaTracing",
            "X-Ray needs xray:PutTraceSegments on Resource '*', which the "
            "least-privilege roles avoid; per-stage timings are logged as JSON "
            "instead. Tracing is a follow-up for a cloud test run.",
        )
    for target in (stack.gateway.function, stack.ai_worker.target):
        _ack(
            target,
            "Serverless-LambdaEventSourceMappingDestination",
            "SQS event source mappings do not support an on-failure destination; "
            "failures are handled by each queue's redrive policy to its DLQ.",
        )
    _ack(
        stack.monitoring.alarm_topic,
        "Serverless-SNSRedrivePolicy",
        "Single e-mail subscription for alarm notices; a lost e-mail is visible "
        "in the CloudWatch alarm state, so a subscription DLQ adds nothing here.",
    )

    for child in stack.node.children:
        if child.node.id.startswith(NOTIFICATIONS_HANDLER_PREFIX):
            _ack(
                child,
                "AwsSolutions-IAM4[Policy::arn:<AWS::Partition>:iam::aws:policy/"
                "service-role/AWSLambdaBasicExecutionRole]",
                "Role of the aws-cdk-lib custom resource that configures the S3 "
                "bucket notification at deploy time; not configurable in the L2.",
            )
