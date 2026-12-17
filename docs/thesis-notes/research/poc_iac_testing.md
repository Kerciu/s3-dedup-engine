# Building and validating an AWS serverless PoC in code only (no deployment): IaC tool choice and test strategy

Scope: S3 (`incoming/` prefix) → SQS → Go Lambda (zip, `provided.al2023`) → SQS → Python container-image Lambda (PyTorch/SSCD) → Aurora PostgreSQL Serverless v2 + pgvector via RDS Data API, plus DynamoDB, Secrets Manager, CloudWatch alarms and AWS Budgets, eu-central-1. Constraint: no AWS account usage at all. State as of 18 Dec 2026.

Repo context (from the working tree, not from the web): `infra/docker/docker-compose.yml` pins `localstack/localstack:3.7.2`, `amazon/aws-cli:2.17.56` and `pgvector/pgvector:0.8.7-pg16-bookworm`.

---

## Q1. CDK (Python) vs SAM vs Terraform: what can be validated fully offline, and does CDK v2 support every feature this PoC needs?

### Takeaway
AWS CDK (Python) is the best fit. With environment-agnostic stacks it synthesises a CloudFormation template locally, and `aws_cdk.assertions` checks that template in plain pytest without deploying. Its L2 constructs cover every resource in the design: Aurora Serverless v2 with min 0 ACU and auto-pause, `enableDataApi` with `grantDataApiAccess`, S3→SQS notifications with a prefix filter, the SQS ESM with `reportBatchItemFailures` and `maxConcurrency`, `DockerImageFunction`, and `GoFunction` (alpha). Budgets is L1 only (`CfnBudget`). SAM CLI can run on top of the synthesised CDK template (`sam local invoke -t cdk.out/...`), so the choice is not either/or. Terraform can `validate` offline, and since v1.7 `terraform test` with `mock_provider` can plan without credentials. It still offers nothing like CDK's assertion library plus the SAM local integration.

### Cited Findings
**CDK: offline synthesis and testing**
- The standard way to test CDK apps uses the `assertions` module with Jest or pytest. "Fine-grained assertions" test specific aspects of the generated CloudFormation template ("this resource has this property with this value"), and AWS calls them "the most frequently used tests". Snapshot tests compare against a stored baseline but break on CDK upgrades, so "you can't rely only on snapshots" — [CDK Guide: Testing CDK applications](https://docs.aws.amazon.com/cdk/v2/guide/testing.html)
- `has_resource_properties` does a partial match by default. Matchers range from lenient (`Match.any_value`) to strict (`Match.object_equals`), `Match.serialized_json` matches inside JSON strings, and `Capture` extracts values for further assertions. `resource_count_is` asserts resource counts. Python example: `Template.from_stack(stack)` inside a pytest function, run with `python -m pytest` — [CDK Guide: Testing](https://docs.aws.amazon.com/cdk/v2/guide/testing.html)
- The CDK guide's own test example removes stack instantiation from `app.py` "so that we don't actually instantiate our stack. We don't want to accidentally deploy it": tests build their own App/Stack — [CDK Guide: Testing](https://docs.aws.amazon.com/cdk/v2/guide/testing.html)
- An environment-agnostic stack (no `env`) synthesises an account- and region-independent template. Lookup methods such as `from_lookup` don't work without an explicit environment. Lookup results are cached in `cdk.context.json`, and when a value is missing the CLI queries the AWS account — [CDK Guide: Context values](https://docs.aws.amazon.com/cdk/latest/guide/context.html), [CDK Guide: configure env](https://docs.aws.amazon.com/cdk/v2/guide/configure-env.md), [aws-cdk issue #8905](https://github.com/aws/aws-cdk/issues/8905)
- cdk-nag checks CDK apps (or CFN templates) against rule packs: AWS Solutions, HIPAA Security, NIST 800-53 rev4/rev5, PCI DSS 3.2.1 and **Serverless**. Violations surface "on synth/deploy" and are written to `policy-validation-report.json` in the cloud assembly. **Current v3 API:** `Validations.of(app).addPlugins(new AwsSolutionsChecks(app))`, with suppressions through `Validations.of(construct).acknowledge({id, reason})`, which requires a reason. A migration guide from v2 exists, so the older `Aspects.of(app).add(AwsSolutionsChecks())` pattern seen in many blog posts is **superseded** — [cdklabs/cdk-nag](https://github.com/cdklabs/cdk-nag)
- SAM CLI works on CDK projects: run `cdk synth` first, then `sam local invoke -t ./cdk.out/<Stack>.template.json <FunctionId>`, `sam local start-lambda -t ...` or `sam local start-api` — [CDK Guide: Local testing CDK apps with SAM](https://docs.aws.amazon.com/cdk/v2/guide/testing-locally-with-sam-cli.html)

**CDK feature support (API reference, current release v2.279.0)**
- `rds.DatabaseCluster` (L2, Stable; "Type last changed: v2.261.0 · 2 Jul 2026"):
  - `serverlessV2MinCapacity` (default 0.5): "For Aurora versions that support the Aurora Serverless v2 auto-pause feature, the smallest value that you can use is 0. For versions that don't support … auto-pause, the smallest value … is 0.5."
  - `serverlessV2AutoPauseDuration`: Duration, default 300 s, allowed range 300 s–86,400 s.
  - `serverlessV2MaxCapacity`: default 2, up to 256.
  - `enableDataApi`: boolean, default false.
  - `grantDataApiAccess(grantee)` grants Data API access to an IAM identity.
  - `credentials` defaults to a Secrets Manager-generated password, with user 'postgres' for PostgreSQL. `manageMasterUserPassword` is also available.
  - Built-in metric helpers include `metricServerlessDatabaseCapacity()` and `metricACUUtilization()`, usable for CloudWatch alarms.
  - `writer: ClusterInstance.serverlessV2(...)`.
  - Source: [CDK API: DatabaseCluster](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-cdk-lib.aws_rds.DatabaseCluster.html)
- Min 0 ACU in the L2 construct arrived in CDK **v2.171.0**. Older versions fail synthesis with a ">= 0.5" error. Engine floor: PostgreSQL 16.3/15.7/14.12/13.15 (secondary source, Japanese blog) — [Classmethod blog](https://dev.classmethod.jp/articles/aws-cdk-minimum-acu-0-for-aurora-serverless-v2/). Auto-pause is enabled by min capacity = 0, and open user connections prevent pausing — [Aurora auto-pause docs](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- `SqsEventSourceProps` (Stable; "Type last changed: v2.254.0 · 13 May 2026"):
  - `reportBatchItemFailures` (default false).
  - `maxConcurrency` ("limits the number of concurrent instances of the function that an Amazon SQS event source can invoke").
  - `batchSize` 1–10, up to 10,000 with `maxBatchingWindow`; `maxBatchingWindow` 0–5 min.
  - `filters`, `provisionedPollerConfig`, `metricsConfig`.
  - Source: [CDK API: SqsEventSourceProps](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-cdk-lib.aws_lambda_event_sources.SqsEventSourceProps.html)
- S3 → SQS notifications: `bucket.addEventNotification(EventType, new s3n.SqsDestination(queue), {prefix, suffix})` passes a `NotificationKeyFilter`. Adding an event notification **creates a custom resource** (a Lambda-backed handler with its own role, needing `s3:PutBucketNotification` and `s3:GetBucketNotification`). `notificationsSkipDestinationValidation` can skip S3's destination permission check — [CDK API: aws_s3 README](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-cdk-lib.aws_s3-readme.html)
- `GoFunction` lives in the separate package `aws-cdk.aws-lambda-go-alpha` (version 2.279.0-alpha.0). It is **Experimental**: "its API may change in any release, without a major version bump."
  - Bundling uses local Go (≥1.11) if installed, otherwise a Lambda-compatible Docker image (`sam/build-provided.al2023`). It sets `GOOS=linux` and `GOARCH` from the function architecture, and names the binary `bootstrap`.
  - **The README says the default runtime is `PROVIDED_AL2`**, so the PoC must set `runtime=lambda_.Runtime.PROVIDED_AL2023` explicitly.
  - Source: [CDK API: aws-lambda-go-alpha README](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-lambda-go-alpha-readme.html)
- `budgets.CfnBudget` is an **L1** construct with no L2 equivalent shown ("Type last changed: v2.275.0 · 26 Oct 2026"). Props: `budget` (BudgetDataProperty with `budgetLimit`, `timeUnit`, `budgetType`, `costFilters`/`filterExpression`), `notificationsWithSubscribers`, and `resourceTags`. A budget can have up to 5 notifications, each with 1 SNS and up to 10 email subscribers — [CDK API: CfnBudget](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-cdk-lib.aws_budgets.CfnBudget.html)

**SAM**
- `sam local invoke` runs functions "in Docker containers using the same runtime environment as AWS Lambda". Limitation: "If your function makes API calls to other AWS services, those calls reach real AWS resources", and Docker must be installed and running — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html), [SAM: sam local invoke](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/serverless-sam-cli-using-invoke.html)
- `sam local invoke` takes an event file (`-e event.json`) or stdin, and `--env-vars` overrides environment variables per function from JSON or a `.env` file — [SAM: sam local invoke](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/serverless-sam-cli-using-invoke.html)
- `sam validate --lint` runs cfn-lint on the template. Documented examples include template-size limits, `Fn::GetAtt` parameters and `Fn::If` syntax — [SAM: sam validate](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-cli-command-reference-sam-validate.html), [What's New 2023-01](https://aws.amazon.com/about-aws/whats-new/2023/01/validate-aws-serverless-application-model-templates-cloudformation-linter)

**Terraform**
- `terraform validate` "does not validate remote services, such as remote state or provider APIs" and runs "regardless of any provided variables or existing state". It requires an initialised directory with plugins installed. `terraform init -backend=false` prepares validation without touching the backend — [Terraform: validate](https://developer.hashicorp.com/terraform/cli/commands/validate)
- Since Terraform **v1.7.0**, `terraform test` supports `mock_provider`. It lets you "test parts of your module without creating infrastructure or requiring credentials" and generates fake data for computed attributes. Mocking works only inside the `terraform test` language — [Terraform: test mocking](https://developer.hashicorp.com/terraform/language/tests/mocking)
- A plain `terraform plan` with the AWS provider normally needs credentials. Community recipes use `skip_credentials_validation`, `skip_requesting_account_id`, `skip_metadata_api_check` and dummy keys, with reported pitfalls: errors persist when a profile is set, and resources that build ARNs need an account ID. This is forum-level evidence, not an official recipe — [HashiCorp Discuss](https://discuss.hashicorp.com/t/how-to-skip-all-aws-provider-credentials-checks/71568), [HashiCorp Discuss 2](https://discuss.hashicorp.com/t/specifying-skip-credentials-validation-but-still-getting-error-validating-provider-credentials/44553), [terraform-provider-aws #5584](https://github.com/terraform-providers/terraform-provider-aws/issues/5584)

### Inferences
- **Recommendation: CDK v2 in Python, pinned to a 2.27x release.**
  - It matches the worker's language and the existing pytest, uv and mypy toolchain.
  - A synthesised template plus `Template.from_stack` assertions plus cdk-nag (AwsSolutions and Serverless packs) is the strongest offline evidence any of the three tools can produce.
  - SAM CLI can then reuse `cdk.out` for local invocation, so "CDK vs SAM" is really "CDK for IaC, SAM CLI for local invoke".
- **Offline synth rule:** keep stacks environment-agnostic, or use a dummy env with a committed `cdk.context.json`. Avoid `Vpc.from_lookup` and other lookups, and create the VPC in the stack (needed only for the Aurora cluster). Then `cdk synth` and pytest need no credentials.
- **Assertions to write** (each maps to a design decision in the draft report):
  - `AWS::RDS::DBCluster` with `ServerlessV2ScalingConfiguration.MinCapacity == 0`, `SecondsUntilAutoPause`, `EnableHttpEndpoint == true` and an aurora-postgresql engine version ≥ 16.3.
  - `AWS::Lambda::EventSourceMapping` with `FunctionResponseTypes: ["ReportBatchItemFailures"]` and `ScalingConfig.MaximumConcurrency`.
  - `AWS::SQS::Queue` with a `RedrivePolicy.maxReceiveCount` of 5 and a `VisibilityTimeout` of at least 6 × the function timeout.
  - The bucket-notification custom resource with a prefix filter of `incoming/`.
  - `AWS::Lambda::Function` with `PackageType: Image` for the AI worker and `Runtime: provided.al2023` for the Go gateway.
  - `AWS::CloudWatch::Alarm` on the DLQ depth.
  - `AWS::Budgets::Budget`.
  - IAM policies granting `rds-data:*` on the cluster ARN and `secretsmanager:GetSecretValue` on the secret.
- **Pitfall 1:** `GoFunction` bundles at synth time, so tests need Go (or Docker) available. The repo already has Go, so local bundling works.
- **Pitfall 2:** the GoFunction README says the default runtime is PROVIDED_AL2, so assert on `provided.al2023` explicitly.
- Terraform would need an extra HCL toolchain, and its offline story relies on `mock_provider`, which validates module logic but not the CloudFormation-equivalent template AWS would deploy. For a Python- and Go-centric thesis repo, CDK is lower-friction.

### Gaps
- No official AWS page I read states that `cdk synth` needs no credentials. That claim is inferred from the environment-agnostic and context-lookup docs.
- Not verified: whether `DockerImageFunction.from_image_asset` builds the image during `cdk synth` or only during asset publishing at deploy. Also not verified: how to skip bundling in unit tests (the context key `aws:cdk:bundling-stacks` is commonly used but I did not confirm it against current docs).
- Not confirmed: whether `sam validate --lint` or `sam local invoke` refuse to run without AWS credentials or region configured. The docs list `--profile` and `--region` options but don't say they are required.
- Not verified: whether `CfnBudget` must live in a us-east-1 stack. The CloudFormation resource docs were not fetched.

---

## Q2. LocalStack in late 2026: what is free vs paid, what changed in licensing, and can it run Lambda container images and SQS ESMs?

### Takeaway
**The "free Community image" as the repo uses it is superseded.** Since **23 March 2026** LocalStack for AWS ships as a single image that **requires an auth token**. The free tier is now the **"Hobby"** plan: account and token required, **non-commercial use only**. It includes Lambda, SQS, S3, DynamoDB, Secrets Manager, CloudWatch Metrics and Logs, and CloudFormation. **RDS, RDS Data API, ECR and IAM policy enforcement require the paid Base plan**, and Cost Explorer requires Ultimate. Lambda SQS ESMs with `ReportBatchItemFailures` and `ScalingConfig.MaximumConcurrency` are implemented and available from Hobby. Running a container-image Lambda in LocalStack goes through LocalStack's emulated ECR, which is paid. Older pinned tags such as the repo's `3.7.2` still run without a token, but receive no updates or security patches.

### Cited Findings
- LocalStack announced (Dec 2025, updated 17 Mar 2026) that "Beginning in March 2026, LocalStack for AWS will be delivered as a single, unified version". `localstack/localstack:latest` no longer serves the Community image and prompts for an auth token. "We cannot commit to releasing regular updates to the Community edition"; previous versions "will not receive backport support". Prior release tags "remain available to run without authentication". The free plan provides "equivalent resources that are provided in the community image", is "intended for non-commercial use", and "there will be no more limitations on CI credits for any plan" — [LocalStack blog: The Road Ahead](https://blog.localstack.cloud/the-road-ahead-for-localstack/)
- "Starting March 23, 2026, LocalStack for AWS will ship as a single, unified container image requiring an auth token." Tokens are per user, CI uses a separate CI Auth Token via `LOCALSTACK_AUTH_TOKEN`, and a Student Plan exists through the GitHub Student Developer Pack. Pinning older tags "can be a valid short-term approach" but drifts from AWS parity and accumulates unpatched issues — [LocalStack blog: Single image next steps (5 Mar 2026)](https://blog.localstack.cloud/localstack-single-image-next-steps/)
- The 2026.03.0 release requires an auth token or CI token to start, with a temporary bypass until 6 April 2026 — [LocalStack 2026.03.0 release notes](https://blog.localstack.cloud/localstack-for-aws-release-2026-03-0/) (as summarised in search results; I did not fetch the full page)
- Plans: **Hobby: free, "for hobbyists & other non-commercial usage"**, 30+ services. Base: $39/license/month annual ($45 monthly), 55+ services, persistence and basic IAM enforcement. Ultimate: $89/license/month annual, 110+ services. Enterprise: custom. The Hobby terms prohibit commercial use — [LocalStack pricing](https://www.localstack.cloud/pricing)
- Licensing matrix:
  - Hobby ✅: Lambda, SQS, S3, DynamoDB, Secrets Manager, CloudWatch Metrics, CloudWatch Logs, CloudFormation.
  - Hobby ❌ (Base ✅): **RDS, RDS Data API, ECR, IAM Policy Enforcement**.
  - Ultimate only: Cost Explorer.
  - Budgets is not listed.
  - Source: [LocalStack docs: Licensing](https://docs.localstack.cloud/aws/licensing/)
- Lambda in LocalStack is "available starting with the Hobby plan", but Lambda Layers and Durable Functions are Pro.
  - SQS ESM `FunctionResponseTypes` / ReportBatchItemFailures: fully implemented for Standard and FIFO queues.
  - `ScalingConfig.MaximumConcurrency`: fully implemented for SQS Standard ("caps the poller count when set"; default poller count 5 via `LAMBDA_EVENT_SOURCE_MAPPING_SQS_POLLER_COUNT`).
  - Partially implemented: FIFO queues always use a single poller, and `ProvisionedPollerConfig.MaximumPollers` has no effect.
  - The page does not document `PackageType: Image` as a feature beyond a sample.
  - Source: [LocalStack docs: Lambda](https://docs.localstack.cloud/aws/services/lambda/)
- LocalStack's documented container-image Lambda workflow pushes the image to LocalStack's emulated ECR and uses `ImageUri=localhost.localstack.cloud:4510/<repo>` — [LocalStack tutorial: Lambda ECR container images](https://docs.localstack.cloud/aws/tutorials/lambda-ecr-container-images/). A LocalStack maintainer said on the forum that ECR is in the paid offering, after a user reported that a local-only image could not be pulled — [LocalStack Discuss](https://discuss.localstack.cloud/t/use-custom-lambda-runtime-derived-from-official-images/612)
- LocalStack RDS is "available starting with the Base plan". It supports `aurora-postgresql`, the RDS Data API (6 of 6 tracked operations implemented, including `ExecuteStatement` and `BeginTransaction`) and the `pgvector` extension. `DescribeServerlessV2PlatformVersions` is "Not implemented", and Serverless v2 behaviour such as auto-pause is not documented — [LocalStack docs: RDS](https://docs.localstack.cloud/aws/services/rds/)
- Third-party alternatives cited after the change: moto (MIT, in-process), plus new drop-ins such as "LocalEmu" and "Floci". These are blog-level sources and very young projects — [DEV: LocalStack now requires an account](https://dev.to/peytongreen_dev/localstack-now-requires-an-account-heres-how-to-test-aws-in-python-without-one-in-2026-2153), [DEV: LocalEmu](https://dev.to/tarekcheikh/meet-localemu-the-free-successor-to-localstack-1hna), [Encore: LocalStack alternatives (Oct 2026)](https://encore.dev/articles/localstack-alternatives)

### Inferences
- **Mark as superseded in the thesis:** the phrase "LocalStack free/community edition" describes a product that stopped being updated in March 2026. The repo's pinned `localstack/localstack:3.7.2` still starts without a token, which keeps chapter 5 reproducible. The thesis should say the image is a frozen 2024-era emulator and that newer releases need a (free, non-commercial) Hobby token. An engineering thesis is non-commercial, so Hobby is licence-compatible, but it adds an account dependency to reproducing the results.
- **What a Hobby-token LocalStack can emulate for the PoC** (with the stack deployed through `cdklocal` or CloudFormation): S3 → SQS notification → Go zip Lambda (`provided.al2023`) → SQS → Lambda, with DLQ redrive, ReportBatchItemFailures and MaximumConcurrency, plus DynamoDB, Secrets Manager, and CloudWatch metrics and logs.
- **What it cannot emulate in the free tier:** the Python container-image Lambda (needs ECR, Base), Aurora and the Data API (Base), and IAM enforcement (Base). On Hobby, IAM is not enforced, so permission bugs stay invisible.
- **Practical split:** run the AI worker handler under the Lambda RIE in its own container (Q4), and run the Data API adapter against plain pgvector Postgres through the psycopg adapter or a fake (Q3). LocalStack Hobby is optional, for the S3→SQS→Lambda wiring only.

### Gaps
- I did not find an authoritative list of Hobby-plan feature limits *within* a service: whether S3→SQS notifications or CloudWatch alarm state evaluation are restricted on Hobby.
- I did not confirm whether CDK bootstrapping and `cdklocal deploy` of a stack containing `AWS::RDS::DBCluster` or `AWS::Budgets::Budget` fails or is skipped on Hobby.
- A StackShare page claims LocalStack moved to BSL licensing. I found no official confirmation.

---

## Q3. Local emulation of the RDS Data API against a plain pgvector container

### Takeaway
No well-maintained, free Data API emulator exists. **koxudaxi/local-data-api** supports MySQL and PostgreSQL but is effectively dormant: last release 0.6.12 in Nov 2021, last default-branch commit Jul 2022, open issues requesting `formatRecordsAs`. **moto** implements only `execute_statement` and returns canned results without running SQL. **LocalStack RDS + Data API** needs the paid Base plan. The credible offline approach is a **repository port with two adapters**: psycopg (tested against the real pgvector container, which already runs in compose) and Data API (unit-tested against a stubbed `boto3` `rds-data` client and its request shape, never against a real Data API). Data API transaction semantics, including whether `pg_advisory_xact_lock` holds across HTTP calls, must be listed as unverified until a cloud test.

### Cited Findings
- local-data-api lists "MySQL" and "PostgreSQL" as supported database types and documents a PostgreSQL array limitation (cast to `text[]` as a workaround) — [koxudaxi/local-data-api](https://github.com/koxudaxi/local-data-api)
- local-data-api activity (GitHub API, queried 18 Dec 2026):
  - Not archived.
  - Last release `0.6.12` published 2021-11-19.
  - Latest default-branch commits from 2022-07-27 (dependabot mkdocs bump).
  - Last push to any branch 2024-06-13.
  - 23 open issues, including #226 (Jun 2024) and #225 (Nov 2023) asking for `formatRecordsAs` support.
  - The code base (Python `local_data_api/main.py` plus a Kotlin rewrite) references `BeginTransaction`.
  - Source: [GitHub API: koxudaxi/local-data-api](https://github.com/koxudaxi/local-data-api) (queried with `gh api`)
- moto `rds-data` implements only `execute_statement`. `batch_execute_statement`, `begin_transaction`, `commit_transaction` and `rollback_transaction` are not implemented. "SQL statements are not executed by Moto, so this call will always return 0 records by default", and expected results are queued through `/moto-api/static/rds-data/statement-results` — [moto docs: rds-data](https://docs.getmoto.org/en/latest/docs/services/rds-data.html)
- LocalStack RDS Data API: all 6 tracked operations implemented and pgvector supported, but Base plan only — [LocalStack docs: RDS](https://docs.localstack.cloud/aws/services/rds/), [LocalStack licensing](https://docs.localstack.cloud/aws/licensing/)
- Real Data API facts to design against:
  - Operations: `ExecuteStatement`, `BatchExecuteStatement`, `BeginTransaction`, `CommitTransaction`, `RollbackTransaction`.
  - Every call needs `resourceArn` and `secretArn`.
  - **Supported Aurora PostgreSQL scalar types now include `VECTOR`**, alongside JSONB, UUID and others.
  - Array input parameters are rejected (`ValidationException: Array parameters are not supported`); pass a literal as `stringValue` and cast in SQL.
  - `typeHint` values: DATE, DECIMAL, JSON, TIME, TIMESTAMP, UUID.
  - Source: [Aurora UG: Data API operations reference](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-operations.html)
- Data API calls are synchronous. By default a call is cancelled with a timeout error after **45 s** ("the data isn't inserted"). `continueAfterTimeout` lets the statement keep running. AWS recommends SDK and socket timeouts of at least 1 minute, because a client-side timeout plus a server-side success leads to retries that "might insert duplicate data" — [Aurora UG: Data API timeouts](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-timeouts.html)
- More Data API limits:
  - Writer instance only.
  - Not supported on T instance classes.
  - Aurora PostgreSQL ≥14 requires `scram-sha-256`.
  - 1 MiB response limit.
  - No UUID arrays.
  - TIMESTAMPTZ is returned in UTC.
  - Source: [Aurora UG: Data API limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html)

### Inferences
- **Correction to the draft report:** the draft says Data API parameter types do not include `vector`. The current operations reference lists `VECTOR` among the supported Aurora PostgreSQL scalar types (for results). Passing the embedding as a text literal cast with `::vector` remains safe, but the "no vector type" claim should be rewritten or dropped. I did not verify whether `VECTOR` is accepted as an *input* `SqlParameter` type or only in result sets.
- **Recommended design:** a `DecisionRepository` protocol (`resolve(file_name, embedding, quality, threshold) -> Verdict`) with two implementations:
  - (a) `PsycopgRepository`: the current `db.py` path. Integration-tested against the compose `pgvector` container, which gives real HNSW, `<=>` and advisory-lock semantics.
  - (b) `DataApiRepository`: builds the same PyPika SQL, rewrites parameters into Data API `SqlParameter` form, and wraps calls in `begin_transaction`, `execute_statement(transactionId=…)` and `commit_transaction`/`rollback_transaction`. Unit-tested with `botocore.stub.Stubber` (or a hand-written fake) to assert call order, that `transactionId` is propagated, that rollback runs on exceptions, and that parameter typing is correct.
- **Optional third adapter test:** a tiny in-repo "Data API shim" that implements the 5 operations over psycopg (transactionId mapped to a held connection). Running `DataApiRepository` against the shim and pgvector would exercise the SQL text end to end. This is a test double, not evidence of AWS behaviour, and the thesis must label it so. It is cheaper and more honest than relying on a 2021 emulator.
- Whether a Data API transaction keeps one backend session, so that `pg_advisory_xact_lock` taken in call 1 still holds in call 3, is plausible because the docs model `transactionId` as a server-side transaction, but no AWS document states it (the draft report notes the same). It is a required "test in the cloud" item.

### Gaps
- Not fetched: the API reference stating the Data API's transaction inactivity timeout or maximum lifetime (commonly cited as 3 min idle and 24 h max), and whether `DatabaseResumingException` is returned while an auto-paused cluster resumes. Both matter for the AI-worker retry logic and should be verified on the `BeginTransaction`/`ExecuteStatement` API reference pages.
- No independent evaluation of local-data-api's transaction fidelity (isolation, session reuse) was found.

---

## Q4. Running Lambda handlers locally: Runtime Interface Emulator (RIE) for the container image, and Go handler testing

### Takeaway
The PyTorch AI worker should be built from an AWS Lambda Python base image, which already contains the RIE. `docker run -p 9000:8080 <image>` followed by a POST to `/2015-03-31/functions/function/invocations` exercises the real image (model weights, imports, cold-start code path) offline. `sam local invoke` or `start-lambda` on the CDK template does the same through SAM. For Go, handlers are plain functions with `lambda.Start(handler)` and typed events from `aws-lambda-go/events`, so they are unit-tested directly with `go test` against the existing in-memory fakes (`internal/storage/storagetest`). Neither RIE nor SAM emulates IAM, networking, ESM polling or X-Ray.

### Cited Findings
- RIE is "a lightweight web server and proxy for Lambda's Runtime and Extensions APIs" for testing container-image functions locally. Run `docker run -p 9000:8080 myfunction:latest` and POST to `localhost:9000/2015-03-31/functions/function/invocations`.
  - AWS Lambda base images include RIE. It can also be added to custom images or mounted as the entrypoint.
  - It can test extensions against the Extensions API.
  - Limitations: it does **not** emulate Lambda's orchestrator, security and authentication configuration, or network configuration; it does not support X-Ray; Linux x86-64/arm64 only.
  - Source: [aws/aws-lambda-runtime-interface-emulator](https://github.com/aws/aws-lambda-runtime-interface-emulator)
- SAM local invoke uses Lambda runtime environments "for accurate testing" but "requires Docker". AWS service calls from the function hit real AWS unless redirected — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- SAM can run CDK-defined functions after `cdk synth`: `sam local invoke -t ./cdk.out/<Stack>.template.json <FunctionId>` and `sam local start-lambda` ("a local endpoint that emulates AWS Lambda") — [CDK Guide: testing locally with SAM](https://docs.aws.amazon.com/cdk/v2/guide/testing-locally-with-sam-cli.html)
- Go handlers:
  - Valid signatures run from `func()` to `func(context.Context, TIn) (TOut, error)`, and `main()` calls `lambda.Start(handler)`.
  - For zip deployments the executable "must be named `bootstrap`" at the zip root.
  - AWS best practice: "Separate the Lambda handler from your core logic. With this approach, you can make a more unit-testable function."
  - Initialise SDK clients outside the handler (in `init()`).
  - AWS SDK for Go v1 reached end-of-support on 31 Jul 2025; use v2.
  - Write idempotent code.
  - Source: [Lambda Dev Guide: Go handler](https://docs.aws.amazon.com/lambda/latest/dg/golang-handler.html)
- The CDK `GoFunction` builds the `bootstrap` binary with local Go or the `sam/build-provided.al2023` Docker image, and `commandHooks.beforeBundling` can run `go test` before bundling — [CDK API: aws-lambda-go-alpha README](https://docs.aws.amazon.com/cdk/api/v2/docs/aws-lambda-go-alpha-readme.html)

### Inferences
- **Go gateway Lambda test plan:**
  - Write `func Handle(ctx, events.SQSEvent) (events.SQSEventResponse, error)`, which delegates to the existing `DedupChain` and returns `BatchItemFailures` for failed records.
  - Table-driven tests feed synthetic `SQSEvent` JSON (S3 notification bodies, including duplicate deliveries with the same `sequencer`) and use the `storagetest` fakes.
  - Assert the partial-batch response and idempotency.
  - No emulator is needed. `go test ./...` already runs in the repo.
  - The `SQSEventResponse`/`BatchItemFailures` type names come from the aws-lambda-go `events` package. I did not fetch that package page, so verify the exact identifiers.
- **Python AI-worker Lambda test plan:**
  - (1) Pure unit tests of `handler(event, context)` with a fake `DecisionRepository` and a fake embedder: fast, no torch.
  - (2) A container smoke test: build the image from `public.ecr.aws/lambda/python:3.12` (or 3.13), run it with RIE, POST an SQS-shaped event pointing at a test image, and assert the response or the side effects. This proves the image starts, the pinned SSCD TorchScript loads with its SHA-256 check, and the handler signature is wired. A local run also gives a laptop "init duration" number, which must **not** be reported as Lambda cold start.
  - To reach the other services, the container needs env vars pointing boto3 at a stub or at LocalStack (`AWS_ENDPOINT_URL`) and the repository at the psycopg/pgvector adapter. RIE does not proxy AWS calls.

### Gaps
- I didn't get the RIE's latest release version or date from the page.
- I did not confirm that `sam local invoke` handles `PackageType: Image` functions from a CDK `DockerImageFunction` asset without extra flags. It is commonly done, but the CDK+SAM page I read shows only zip functions.

---

## Q5. Structuring handlers so the domain logic is testable (ports/adapters)

### Takeaway
AWS guidance explicitly recommends a slim handler adapter with core logic behind ports: hexagonal architecture, with a published Python-on-Lambda pattern. The repo already follows this for the gateway (the `DedupPipeline` interface plus `storagetest` fakes). The worker needs a `DecisionRepository` port with psycopg and Data API adapters, plus `ObjectStore`/`Queue` ports for S3 and SQS.

### Cited Findings
- "Simplify your tests and Lambda functions by separating Lambda-specific code from your core business logic. Your Lambda function *handler* should be a slim adapter that takes in event data and passes only the details that matter to your business logic method(s)… Your AWS Lambda functions should not require setting up a complex environment or large amount of dependencies to create and initialize the component under test." — [Lambda Dev Guide: testing guide — Structure your code for testability](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- The hexagonal (ports and adapters) pattern is described in AWS Prescriptive Guidance. Ports are technology-agnostic entry points, and each infrastructure component implements those ports "so changes in those components no longer affect the core domain logic". Lambda is cited as a primary adapter, and secondary adapters wrap external service libraries — [AWS PG: Hexagonal architecture pattern](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/hexagonal-architecture.html), [AWS PG: Building hexagonal architectures on AWS — overview](https://docs.aws.amazon.com/prescriptive-guidance/latest/hexagonal-architectures/overview.html)
- AWS has a pattern "Structure a Python project in hexagonal architecture using AWS Lambda" with domain, ports and adapters components, and a layout separating adapters, entrypoints and tests — [AWS PG pattern](https://docs.aws.amazon.com/prescriptive-guidance/latest/patterns/structure-a-python-project-in-hexagonal-architecture-using-aws-lambda.html)
- "Use mocks for isolated business logic": mocks are valuable "when tests cover complex internal business logic". But "code that is covered by unit tests with mocks should also be covered by testing in the cloud", and you should "avoid using mocked cloud services to validate the proper implementation of service calls" — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- Go guide: "Separate the Lambda handler from your core logic" and "Write idempotent code" — [Lambda Dev Guide: Go handler](https://docs.aws.amazon.com/lambda/latest/dg/golang-handler.html)
- Powertools for AWS Lambda (Python) Idempotency stores records in DynamoDB with INPROGRESS, COMPLETE and EXPIRED states and a configurable JMESPath key (cited in the draft report) — [Powertools Idempotency](https://docs.aws.amazon.com/powertools/python/latest/utilities/idempotency/) *(not re-fetched in this session)*

### Inferences
- **Mapping to the repo:**
  - Domain: `resolve` decision rules (threshold, quality tie rejects), the quality score, and the chunk/full-hash chain.
  - Ports: `DecisionRepository`, `Embedder`, `ObjectStore`, `HashIndex`, `ResultPublisher`.
  - Adapters: psycopg, Data API (boto3 `rds-data`), S3 and DynamoDB via SDK v2 or boto3, SQS.
  - Entrypoints: `lambda_handler(event, context)` and Go `main` with `lambda.Start`.
- This lets the thesis claim, with tests to back it, that **the decision algorithm is identical** between the Compose reference stack and the cloud PoC: the same domain module and the same unit tests run under both adapters. This is the strongest offline correctness claim available.

### Gaps
- None material. The AWS PG hexagonal pages were confirmed only via search-result summaries plus titles, not full fetches.

---

## Q6. How credible is a non-deployed PoC, and which claims require real measurements?

### Takeaway
AWS's own testing guidance says cloud-based tests are "the most accurate measure" of quality. It also says emulators and mocks cannot verify IAM, service quotas, inter-service configuration, or timeout and memory behaviour, and that you "cannot fully replicate a cloud environment locally". A non-deployed PoC can therefore credibly claim:

- **(a)** The IaC synthesises to a valid CloudFormation template whose properties encode the design decisions (assertion tests plus cdk-nag).
- **(b)** The domain logic and adapters are unit-tested and integration-tested against local pgvector and emulators.
- **(c)** The container image starts and serves an invocation under RIE.

It cannot claim anything about latency, cold start, Aurora resume time, Data API transaction or lock behaviour, IAM sufficiency, ESM scaling, or cost under load. These must be presented as hypotheses or as a "test in the cloud" plan.

### Cited Findings
- "Cloud-based tests provide the **most accurate** measure of quality of both your functions and serverless applications." "If you do not create cloud-based tests, you could encounter issues due to differences between your local environment and the deployed environment." — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- "You cannot fully replicate a cloud environment locally. This includes queues, database tables, event buses, and security policies." — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- Mock disadvantages: "Tests that use mocks might pass in desktop environments but fail in the cloud… Service configuration and quotas cannot be tested." Mock frameworks "are limited in testing or detecting AWS Identity and Access Management (IAM) policy or quota limitations" — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- Emulator disadvantages: "Emulated features and APIs typically lag behind service updates", and "Tests that rely on emulators might provide successful results locally, but fail in the cloud due to production security policies, inter-service configurations, or exceeding Lambda quotas." The guide says to "use emulators sparingly", and "When you do use emulation for testing, you must still test in the cloud to verify configuration" — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- SQS-specific example of what local tests miss:
  - Local tests do not verify that "Amazon SQS successfully invokes the Lambda function when it is deployed".
  - Typical misconfigurations: visibility timeout too low, an execution role missing `sqs:ReceiveMessage`/`DeleteMessage`/`GetQueueAttributes`, and test events exceeding the SQS message size quota.
  - In emulation, the calling identity "does not assume a security role as it would in the cloud".
  - Source: [Lambda Dev Guide: testing guide — Challenges testing locally](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- FAQ: even a pure-compute function needs a cloud test because "all Lambda function code has a dependency on timeout and memory settings", and CloudWatch logging permission "cannot be accurately mocked or emulated" — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html)
- AWS lists the three techniques as testing in the cloud, mocks, and emulation, the last with LocalStack named explicitly, and recommends a mix — [Lambda Dev Guide: testing guide](https://docs.aws.amazon.com/lambda/latest/dg/testing-guide.html), [AWS PG: Serverless application testing (intro)](https://docs.aws.amazon.com/prescriptive-guidance/latest/serverless-application-testing/introduction.html)
- The Serverless Test Samples repository (aws-samples, MIT-0) is AWS's reference for mock, emulation and cloud tests — [aws-samples/serverless-test-samples](https://github.com/aws-samples/serverless-test-samples). An aggregator reports the last push as Aug 2024 — [ecosyste.ms](https://awesome.ecosyste.ms/projects/github.com%2Faws-samples%2Fserverless-test-samples)
- Aurora resume behaviour is service-side: auto-pause is driven by min ACU = 0, and open connections block pausing — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html). LocalStack does not document Serverless v2 auto-pause emulation (`DescribeServerlessV2PlatformVersions` is not implemented) — [LocalStack RDS](https://docs.localstack.cloud/aws/services/rds/)

### Inferences
- **Claims a thesis can make without deployment (evidence in parentheses):**
  1. The architecture is expressible as IaC that synthesises to CloudFormation for eu-central-1 (`cdk synth` artefact committed or reproducible).
  2. Every documented configuration decision is encoded and checked (pytest `Template` assertions: min 0 ACU, Data API on, ReportBatchItemFailures, MaximumConcurrency, DLQ `maxReceiveCount` 5, prefix filter `incoming/`, image vs zip packaging, alarms, budget).
  3. Static best-practice checks pass, or are acknowledged with reasons (cdk-nag AwsSolutions and Serverless report).
  4. The decision algorithm is unchanged (the same domain tests pass under both adapters, and the psycopg adapter is integration-tested on pgvector).
  5. The handlers parse realistic S3→SQS events, are idempotent under duplicate delivery, and return partial batch failures (unit tests with recorded event fixtures).
  6. The AI-worker container image builds and serves an invocation (RIE smoke test).
  7. Optionally, the S3→SQS→Go-Lambda wiring works in an emulator (LocalStack Hobby; label it emulated, with IAM not enforced).
- **Claims that require cloud measurement, to be stated as hypotheses or future work with a test plan:**
  - Lambda cold start and init duration for the PyTorch image, with or without SnapStart.
  - End-to-end latency from S3 notification to decision.
  - Aurora resume time from 0 ACU and its effect on Data API calls.
  - Data API per-call latency and whether the advisory lock survives across calls.
  - Throughput under the global lock.
  - IAM least-privilege sufficiency.
  - ESM scaling and MaximumConcurrency behaviour.
  - CloudWatch alarm firing.
  - Budget notifications.
  - Real cost.
- **Wording for the thesis:** call it a *"zweryfikowany statycznie i lokalnie prototyp IaC"* (a statically and locally verified IaC prototype), not a "wdrożenie" (deployment), consistent with chapter 5.3's existing caveat that S3 and DynamoDB timings come from emulation. Where the draft gives numbers from AWS docs (e.g. Aurora resume ≈15 s), cite them as vendor-documented values, not measured ones.
- **Optional middle ground the author may decide on** (it is outside "no AWS account at all"): a single `cdk deploy` plus a scripted cloud test run, then `cdk destroy`, would convert most hypotheses into measurements. Otherwise, list it as the first future-work item with the exact test cases above.

### Gaps
- The AWS Prescriptive Guidance "Serverless application testing" best-practices and techniques pages returned 404 at the URLs tried (they may have moved). Content was taken from the Lambda Developer Guide testing page, which covers the same material.
- I found no AWS Well-Architected (Serverless Lens) text specifically on non-deployed PoCs, and did not search it in depth.
