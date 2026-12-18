#!/usr/bin/env python3
"""CDK entry point: `cdk synth -c budgetEmail=... -c budgetLimitUsd=...`.

Synthesis runs cdk-nag (AwsSolutions and Serverless packs) as validation
plugins, so an unacknowledged finding fails the synth.
"""

from dedup_stack import build_app

app, _ = build_app()
app.synth()
