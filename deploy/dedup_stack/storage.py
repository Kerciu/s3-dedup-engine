"""S3 bucket (incoming/, payloads/, metadata/) and the DynamoDB index table."""

from __future__ import annotations

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_notifications as s3n
from aws_cdk import aws_sqs as sqs
from constructs import Construct

from dedup_stack import config


class Storage(Construct):
    def __init__(self, scope: Construct, construct_id: str) -> None:
        super().__init__(scope, construct_id)
        # RemovalPolicy.DESTROY without auto_delete_objects: a thesis stack is
        # meant to be removable, but `cdk destroy` fails on a non-empty bucket
        # instead of silently deleting data (and needs no extra custom resource).
        self.bucket = s3.Bucket(
            self,
            "Bucket",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            removal_policy=RemovalPolicy.DESTROY,
            lifecycle_rules=[
                s3.LifecycleRule(
                    id="expire-incoming",
                    prefix=config.INCOMING_PREFIX,
                    expiration=Duration.days(config.INCOMING_EXPIRATION_DAYS),
                    abort_incomplete_multipart_upload_after=Duration.days(1),
                )
            ],
        )
        # One table: CHUNK#/FULL#/FILE# index records and EVENT# idempotency
        # records; only the latter carry the ExpiresAt TTL attribute.
        self.table = dynamodb.Table(
            self,
            "Table",
            partition_key=dynamodb.Attribute(
                name="PK", type=dynamodb.AttributeType.STRING
            ),
            sort_key=dynamodb.Attribute(name="SK", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="ExpiresAt",
            point_in_time_recovery_specification=dynamodb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True
            ),
            removal_policy=RemovalPolicy.DESTROY,
        )

    def notify_incoming(self, queue: sqs.IQueue) -> None:
        """Send s3:ObjectCreated:* under incoming/ (and nothing else) to queue.

        payloads/ and metadata/ are written by gateway-fn itself, so they must
        never notify: that would loop the pipeline.
        """
        self.bucket.add_event_notification(
            s3.EventType.OBJECT_CREATED,
            s3n.SqsDestination(queue),
            s3.NotificationKeyFilter(prefix=config.INCOMING_PREFIX),
        )
