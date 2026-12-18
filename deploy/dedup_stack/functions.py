"""gateway-fn (Go, zip) and ai-worker-fn (Python container image).

Each function has its own role and log group. Permissions are granted
statement by statement, scoped to the bucket prefixes, the table, the queues
and the cluster it actually uses.
"""

from __future__ import annotations

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_ecr_assets as ecr_assets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_event_sources as event_sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_rds as rds
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from dedup_stack import config
from dedup_stack.config import ConfigError, StackParams

LAMBDA_PRINCIPAL = "lambda.amazonaws.com"


def _function_role(scope: Construct, construct_id: str, purpose: str) -> iam.Role:
    # No AWSLambdaBasicExecutionRole: log permissions are granted on the
    # function's own log group only.
    return iam.Role(
        scope,
        construct_id,
        assumed_by=iam.ServicePrincipal(LAMBDA_PRINCIPAL),
        description=purpose,
    )


def _log_group(scope: Construct, construct_id: str) -> logs.LogGroup:
    return logs.LogGroup(
        scope,
        construct_id,
        retention=logs.RetentionDays.TWO_WEEKS,
        removal_policy=RemovalPolicy.DESTROY,
    )


def _objects(bucket: s3.IBucket, prefix: str) -> str:
    return bucket.arn_for_objects(f"{prefix}*")


def _grant_logs(role: iam.Role, log_group: logs.LogGroup) -> None:
    role.add_to_policy(
        iam.PolicyStatement(
            actions=["logs:CreateLogStream", "logs:PutLogEvents"],
            resources=[log_group.log_group_arn],
        )
    )


def _grant_list_bucket(role: iam.Role, bucket: s3.IBucket) -> None:
    # Without s3:ListBucket a GetObject/HeadObject/CopyObject on a missing key
    # returns 403 AccessDenied instead of 404 NoSuchKey, and both functions
    # map NoSuchKey to "incoming object already gone".
    role.add_to_policy(
        iam.PolicyStatement(actions=["s3:ListBucket"], resources=[bucket.bucket_arn])
    )


class GatewayFunction(Construct):
    """Binary stage (dedup-incoming) and final stage (dedup-results)."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        params: StackParams,
        bucket: s3.IBucket,
        table: dynamodb.ITable,
        incoming: sqs.IQueue,
        results: sqs.IQueue,
        semantic: sqs.IQueue,
    ) -> None:
        super().__init__(scope, construct_id)
        asset_dir = params.gateway_asset_dir
        if not (asset_dir / "bootstrap").is_file():
            raise ConfigError(
                f"gateway-fn binary not found at {asset_dir / 'bootstrap'}; run "
                "deploy/scripts/build_gateway.sh or pass -c gatewayAssetPath=<dir>"
            )
        self.log_group = _log_group(self, "LogGroup")
        self.role = _function_role(
            self, "Role", "gateway-fn: binary and final dedup stages"
        )
        self._grant(bucket, table, semantic)
        _grant_logs(self.role, self.log_group)

        self.function = lambda_.Function(
            self,
            "Function",
            description="gateway-fn: chunk/full-hash stage and final writes",
            runtime=lambda_.Runtime.PROVIDED_AL2023,
            architecture=lambda_.Architecture.ARM_64,
            handler="bootstrap",
            code=lambda_.Code.from_asset(str(asset_dir)),
            memory_size=config.GATEWAY_MEMORY_MB,
            timeout=Duration.seconds(config.GATEWAY_TIMEOUT_S),
            role=self.role,
            log_group=self.log_group,
            environment={
                "DEDUP_BUCKET": bucket.bucket_name,
                "METADATA_TABLE": table.table_name,
                "SEMANTIC_QUEUE_URL": semantic.queue_url,
                "INCOMING_QUEUE_ARN": incoming.queue_arn,
                "RESULTS_QUEUE_ARN": results.queue_arn,
                "DEDUP_THRESHOLD": params.dedup_threshold,
                "IDEMPOTENCY_LEASE_SECONDS": str(config.IDEMPOTENCY_LEASE_S),
            },
        )
        self.function.add_event_source(
            event_sources.SqsEventSource(
                incoming,
                batch_size=config.INCOMING_BATCH_SIZE,
                report_batch_item_failures=True,
                max_concurrency=params.incoming_max_concurrency,
            )
        )
        self.function.add_event_source(
            event_sources.SqsEventSource(
                results,
                batch_size=config.RESULTS_BATCH_SIZE,
                report_batch_item_failures=True,
                max_concurrency=params.results_max_concurrency,
            )
        )

    def _grant(
        self, bucket: s3.IBucket, table: dynamodb.ITable, semantic: sqs.IQueue
    ) -> None:
        incoming = _objects(bucket, config.INCOMING_PREFIX)
        payloads = _objects(bucket, config.PAYLOADS_PREFIX)
        metadata = _objects(bucket, config.METADATA_PREFIX)
        statements = [
            # Download, CopyObject source and delete of the incoming object.
            iam.PolicyStatement(
                actions=["s3:GetObject", "s3:DeleteObject"], resources=[incoming]
            ),
            # CopyObject destination and metadata JSON.
            iam.PolicyStatement(
                actions=["s3:PutObject"], resources=[payloads, metadata]
            ),
            # HeadObject of the incumbent payload and its retirement.
            iam.PolicyStatement(
                actions=["s3:GetObject", "s3:DeleteObject"], resources=[payloads]
            ),
            # Retirement of the incumbent's metadata.
            iam.PolicyStatement(actions=["s3:DeleteObject"], resources=[metadata]),
            iam.PolicyStatement(
                actions=[
                    "dynamodb:GetItem",
                    "dynamodb:PutItem",
                    "dynamodb:UpdateItem",
                    "dynamodb:DeleteItem",
                    "dynamodb:Query",
                ],
                resources=[table.table_arn],
            ),
            iam.PolicyStatement(
                actions=["sqs:SendMessage"], resources=[semantic.queue_arn]
            ),
        ]
        for statement in statements:
            self.role.add_to_policy(statement)
        _grant_list_bucket(self.role, bucket)


class AiWorkerFunction(Construct):
    """SSCD embedding, quality score and the verdict over the Data API."""

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        params: StackParams,
        bucket: s3.IBucket,
        cluster: rds.DatabaseCluster,
        semantic: sqs.IQueue,
        results: sqs.IQueue,
    ) -> None:
        super().__init__(scope, construct_id)
        if cluster.secret is None:
            raise ConfigError("the Aurora cluster has no generated secret")
        self.log_group = _log_group(self, "LogGroup")
        self.role = _function_role(
            self, "Role", "ai-worker-fn: embeddings and verdict via the Data API"
        )
        self.role.add_to_policy(
            iam.PolicyStatement(
                actions=["s3:GetObject"],
                resources=[_objects(bucket, config.INCOMING_PREFIX)],
            )
        )
        _grant_list_bucket(self.role, bucket)
        self.role.add_to_policy(
            iam.PolicyStatement(
                actions=["sqs:SendMessage"], resources=[results.queue_arn]
            )
        )
        cluster.grant_data_api_access(self.role)
        _grant_logs(self.role, self.log_group)

        self.function = lambda_.DockerImageFunction(
            self,
            "Function",
            description="ai-worker-fn: SSCD embedding, quality score, verdict",
            code=lambda_.DockerImageCode.from_image_asset(
                str(config.REPO_ROOT / "services" / "ai_worker"),
                file="Dockerfile.lambda",
                platform=ecr_assets.Platform.LINUX_AMD64,
            ),
            architecture=lambda_.Architecture.X86_64,
            snap_start=(
                lambda_.SnapStartConf.ON_PUBLISHED_VERSIONS
                if params.snap_start
                else None
            ),
            memory_size=params.ai_worker_memory_mb,
            timeout=Duration.seconds(config.AI_WORKER_TIMEOUT_S),
            role=self.role,
            log_group=self.log_group,
            environment={
                "DB_CLUSTER_ARN": cluster.cluster_arn,
                "DB_SECRET_ARN": cluster.secret.secret_arn,
                "DB_NAME": config.DB_NAME,
                "RESULTS_QUEUE_URL": results.queue_url,
                "AI_WORKER_TORCH_THREADS": str(config.AI_WORKER_TORCH_THREADS),
                "LOG_LEVEL": "INFO",
            },
        )
        target: lambda_.IFunction = self.function
        if params.snap_start:
            # SnapStart applies to published versions only, so the queue must
            # invoke an alias of the current version, not $LATEST.
            target = lambda_.Alias(
                self,
                "Live",
                alias_name="live",
                version=self.function.current_version,
            )
        self.target = target
        target.add_event_source(
            event_sources.SqsEventSource(
                semantic,
                batch_size=config.SEMANTIC_BATCH_SIZE,
                report_batch_item_failures=True,
                max_concurrency=params.semantic_max_concurrency,
            )
        )
