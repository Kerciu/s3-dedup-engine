"""DedupStack: the target AWS architecture of the soft-deduplication gateway.

S3 incoming/ -> dedup-incoming -> gateway-fn (binary stage) -> dedup-semantic
-> ai-worker-fn (Aurora/pgvector via the Data API) -> dedup-results ->
gateway-fn (final writes). Synthesised only; never deployed in this work.
"""

from __future__ import annotations

from typing import Any

from aws_cdk import Stack
from constructs import Construct

from dedup_stack import config
from dedup_stack.config import StackParams
from dedup_stack.database import Database
from dedup_stack.functions import AiWorkerFunction, GatewayFunction
from dedup_stack.monitoring import Monitoring
from dedup_stack.nag import acknowledge_findings
from dedup_stack.queues import WorkQueue
from dedup_stack.storage import Storage


class DedupStack(Stack):
    def __init__(
        self, scope: Construct, construct_id: str, *, params: StackParams, **kwargs: Any
    ) -> None:
        super().__init__(scope, construct_id, **kwargs)
        self.params = params

        self.monitoring = Monitoring(
            self,
            "Monitoring",
            email=params.budget_email,
            budget_limit_usd=params.budget_limit_usd,
        )
        topic = self.monitoring.alarm_topic
        self.incoming = WorkQueue(
            self,
            "DedupIncoming",
            consumer_timeout_s=config.GATEWAY_TIMEOUT_S,
            alarm_topic=topic,
        )
        self.semantic = WorkQueue(
            self,
            "DedupSemantic",
            consumer_timeout_s=config.AI_WORKER_TIMEOUT_S,
            alarm_topic=topic,
        )
        self.results = WorkQueue(
            self,
            "DedupResults",
            consumer_timeout_s=config.GATEWAY_TIMEOUT_S,
            alarm_topic=topic,
        )

        self.storage = Storage(self, "Storage")
        self.storage.notify_incoming(self.incoming.queue)
        self.database = Database(self, "Database", max_acu=params.aurora_max_acu)

        self.gateway = GatewayFunction(
            self,
            "GatewayFn",
            params=params,
            bucket=self.storage.bucket,
            table=self.storage.table,
            incoming=self.incoming.queue,
            results=self.results.queue,
            semantic=self.semantic.queue,
        )
        self.ai_worker = AiWorkerFunction(
            self,
            "AiWorkerFn",
            params=params,
            bucket=self.storage.bucket,
            cluster=self.database.cluster,
            semantic=self.semantic.queue,
            results=self.results.queue,
        )
        acknowledge_findings(self)
