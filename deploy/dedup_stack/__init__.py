"""CDK app for the soft-deduplication PoC (synthesis only, never deployed here)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from aws_cdk import App, Environment, Tags, Validations
from cdk_nag import AwsSolutionsChecks, ServerlessChecks

from dedup_stack import config
from dedup_stack.config import StackParams
from dedup_stack.stack import DedupStack

STACK_NAME = "S3DedupPoc"


def build_app(
    context: Mapping[str, Any] | None = None, outdir: str | None = None
) -> tuple[App, DedupStack]:
    """Build the app with its single stack, the project tag and cdk-nag.

    The region is fixed and the account left unresolved: the stack performs no
    lookups, so synthesis needs neither credentials nor network access.
    """
    app = App(context=dict(context) if context else None, outdir=outdir)
    params = StackParams.from_context(app.node)
    stack = DedupStack(
        app,
        STACK_NAME,
        params=params,
        env=Environment(region=config.REGION),
        description="S3 image soft-deduplication PoC (thesis, synth only)",
    )
    Tags.of(app).add(config.PROJECT_TAG_KEY, config.PROJECT_TAG_VALUE)
    Validations.of(app).add_plugins(AwsSolutionsChecks(app), ServerlessChecks(app))
    return app, stack


__all__ = ["STACK_NAME", "DedupStack", "StackParams", "build_app"]
