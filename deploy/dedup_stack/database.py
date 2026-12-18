"""Aurora PostgreSQL Serverless v2 (pgvector) reached only through the Data API."""

from __future__ import annotations

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_rds as rds
from constructs import Construct

from dedup_stack import config

# Floor for this design: pgvector 0.8 (16.8+ / 17.4+), Data API in
# eu-central-1 and Serverless v2 auto-pause. 17.9 is the newest 17.x enum in
# aws-cdk-lib 2.279.0 and ships pgvector 0.8.1.
ENGINE_VERSION = rds.AuroraPostgresEngineVersion.VER_17_9


class Database(Construct):
    def __init__(self, scope: Construct, construct_id: str, *, max_acu: float) -> None:
        super().__init__(scope, construct_id)
        # Isolated subnets only: no NAT gateway and no interface endpoints. The
        # functions run outside the VPC and talk to the cluster over the Data
        # API, so nothing inside the VPC needs a route out.
        self.vpc = ec2.Vpc(
            self,
            "Vpc",
            max_azs=2,
            nat_gateways=0,
            subnet_configuration=[
                ec2.SubnetConfiguration(
                    name="db",
                    subnet_type=ec2.SubnetType.PRIVATE_ISOLATED,
                    cidr_mask=24,
                )
            ],
            restrict_default_security_group=False,
        )
        # Thesis stack: deletion protection off and no final snapshot, so the
        # stack can be removed completely after a test run.
        self.cluster = rds.DatabaseCluster(
            self,
            "Cluster",
            engine=rds.DatabaseClusterEngine.aurora_postgres(version=ENGINE_VERSION),
            writer=rds.ClusterInstance.serverless_v2("writer"),
            serverless_v2_min_capacity=0,
            serverless_v2_max_capacity=max_acu,
            serverless_v2_auto_pause_duration=Duration.seconds(
                config.AURORA_AUTO_PAUSE_S
            ),
            enable_data_api=True,
            credentials=rds.Credentials.from_generated_secret(config.DB_ADMIN_USER),
            default_database_name=config.DB_NAME,
            vpc=self.vpc,
            vpc_subnets=ec2.SubnetSelection(
                subnet_type=ec2.SubnetType.PRIVATE_ISOLATED
            ),
            storage_encrypted=True,
            iam_authentication=True,
            deletion_protection=False,
            removal_policy=RemovalPolicy.DESTROY,
        )
