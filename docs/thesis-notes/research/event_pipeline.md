# Event-driven pipeline design on AWS for image soft-deduplication (S3 → SQS → Lambda choreography, eu-central-1)

Scope: verify or refute the facts behind the proposed flow `incoming/` PutObject → S3 notification → SQS `dedup-incoming` → `gateway-fn` (Go) → SQS `dedup-semantic` → `ai-worker-fn` (Python) → SQS `dedup-results` → `gateway-fn` (final writes), and compare it with orchestration alternatives. The draft report checked against these notes is `C:/Users/Kacper/Downloads/Architektura deduplikacji obrazów w AWS.md` (written in Polish). Its claims are marked **VERIFIED**, **REFUTED**, **SUPERSEDED** (correct when written, outdated by December 2026) or **UNVERIFIED** (not re-checked in this session). All AWS docs were fetched on 2026-12-18.

## Q1. S3 event notifications: delivery, `sequencer`, filters, SQS/FIFO destinations, queue policy, EventBridge

### Takeaway
S3 notifications are at-least-once and unordered, and duplicates are possible. They can target only **standard** SQS queues: FIFO needs EventBridge. `sequencer` orders events only for the same key, and only for PUT/DELETE. The draft's S3 claims hold. The draft misses some details the Go code needs: object keys arrive URL-encoded, a separate `s3:TestEvent` format exists, and messages can be up to 64 KB.

### Cited Findings
- **VERIFIED.** "Amazon S3 event notifications are designed to be delivered at least once. Typically, event notifications are delivered in seconds but can sometimes take a minute or longer." — [S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html)
- **VERIFIED.** Notifications "aren't guaranteed to arrive in the same order that the events occurred. On rare occasions, Amazon S3's retry mechanism might cause duplicate S3 Event Notifications for the same object event." — [S3 event types and destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)
- **VERIFIED.** S3 supports four destinations (SNS, SQS, Lambda, EventBridge), and each notification configuration has exactly one destination type. — [S3 event types and destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)
- **VERIFIED.** "Amazon Simple Queue Service FIFO (First-In-First-Out) queues aren't supported as an Amazon S3 event notification destination. To send a notification for an Amazon S3 event to an Amazon SQS FIFO queue, you can use Amazon EventBridge." SNS FIFO is not allowed either. The queue must be in the same Region as the bucket. — [S3 event types and destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)
- **NEW.** "AWS Lambda durable functions aren't supported as an Amazon S3 event notification destination." — [S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html)
- **VERIFIED.** The loop warning: "If your notification writes to the same bucket that triggers the notification, it could cause an execution loop… To avoid this, use two buckets, or configure the trigger to only apply to a prefix used for incoming objects." — [S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html)
- `s3:ObjectCreated:*` covers Put, Post, Copy and CompleteMultipartUpload. CompleteMultipartUpload also covers objects created with UploadPartCopy. — [S3 event types and destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)
- Lifecycle expirations do not emit `s3:ObjectRemoved:*`. Separate `s3:LifecycleExpiration:*` events exist for them. — [S3 event types and destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)
- **NEW, message size.** "Amazon S3 event notification messages can be up to 64 KB. We recommend that you set the queue's `MaximumMessageSize` attribute to at least 64 KB. If an event notification exceeds the queue's configured `MaximumMessageSize`, Amazon SQS rejects the notification and doesn't deliver the event." — [S3 event types and destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)
- **`sequencer` semantics (VERIFIED, with nuance).**
  - The field is "A string representation of a hexadecimal value used to determine event sequence; only used with PUT and DELETE requests".
  - "If you compare the `sequencer` strings from two event notifications on the same object key, the event notification with the greater `sequencer` hexadecimal value is the event that occurred later."
  - "You can't use the `sequencer` key value to determine the order for events on different object keys."
  - "The `sequencer` strings can be of different lengths. So, to compare these values, first left-pad the shorter value with zeros, and then do a lexicographical comparison."
  - AWS recommends storing sequencer values when you maintain an index of objects.

  Source: [S3 event message structure](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-content-structure.html)
- **NEW, needed for the Go parser.**
  - The event structure is now version 2.7. AWS recommends an equal-to check on the major version and a greater-or-equal check on the minor version, and says to ignore unknown fields.
  - "The object key name value is URL encoded. For example, `red flower.jpg` becomes `red+flower.jpg`."
  - `s3:TestEvent` "uses a different format than regular S3 event notifications" (no `Records` array). The handler must recognise it.

  Source: [S3 event message structure](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-content-structure.html)
- **Queue policy (VERIFIED requirement).** The SQS access policy must allow `"Principal": {"Service": "s3.amazonaws.com"}` and `"Action": ["SQS:SendMessage"]`, with conditions `ArnLike aws:SourceArn arn:aws:s3:*:*:<bucket>` and `StringEquals aws:SourceAccount <owner-account>`. If the queue uses a customer-managed KMS key, the key policy must grant `s3.amazonaws.com` the actions `kms:GenerateDataKey` and `kms:Decrypt`. — [Granting permissions to publish event notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/grant-destinations-permissions-to-s3.html)
- **EventBridge as the alternative destination.**
  - "Unlike other destinations, you don't need to select which event types you want to deliver. After EventBridge is enabled, all events below are sent to EventBridge."
  - EventBridge rules then filter and route to more targets, including SQS FIFO.
  - The "Object Created" event carries a `reason` field (PutObject, POST Object, CopyObject or CompleteMultipartUpload).

  Source: [S3: Using EventBridge](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventBridge.html)
- **VERIFIED.** Lambda recursive loop detection covers "your functions, Amazon SQS, Amazon S3, Amazon SNS, and Amazon EventBridge Custom event buses". It stops a chain after "approximately 16" invocations, in all commercial Regions.
  - For Go it requires AWS SDK for Go V2 1.57.0 or later.
  - Loops through DynamoDB are not detected.
  - A message stopped this way is still retried until `maxReceiveCount` sends it to the DLQ.
  - The draft's date ("since October 2024") was **not re-verified**.

  Source: [Lambda recursive loop detection](https://docs.aws.amazon.com/lambda/latest/dg/invocation-recursion.html)

### Inferences
- A prefix filter `incoming/` with `ObjectCreated:*` is the AWS-recommended loop guard. Writes to `payloads/` and `metadata/` cannot re-trigger the pipeline. The `CopyObject` into `payloads/` emits `ObjectCreated:Copy`, but the prefix filter excludes it.
- `gateway-fn` must do three things when parsing events:
  - URL-decode the key (`url.QueryUnescape`, which also turns `+` into a space).
  - Skip `s3:TestEvent`.
  - Handle the `sequencer` as a left-padded hex string when comparing.
- Using `bucket/key/sequencer` (or `versionId` when versioning is on) as the idempotency key is consistent with the documented semantics: a duplicate notification for the same object event refers to the same sequencer. The docs do not state in so many words that a duplicate carries an identical `sequencer`. That claim rests on the AWS Storage Blog post the draft cites, which was not re-fetched here.
- Direct S3 → SQS is simpler and cheaper than S3 → EventBridge → SQS for this PoC. EventBridge is worth it only if FIFO ordering, multiple consumers or archive/replay is needed. Enabling it sends *all* bucket events to the bus, so a rule filter is needed.

### Gaps
- EventBridge pricing and delivery latency for S3 events were not fetched, so the trade-off is qualitative only.
- The date S3 joined Lambda recursion detection (the draft says October 2024) was not re-verified.

## Q2. SQS standard vs FIFO, visibility timeout, DLQ, retention, message size

### Takeaway
Use standard queues (S3 cannot target FIFO). Set visibility timeout ≥ 6 × function timeout + batching window, `maxReceiveCount` ≥ 5, and a DLQ retention longer than the source's. The draft's numbers are correct. The 1 MiB message limit is current (256 KiB is the old value). FIFO would cap concurrency at the number of message groups and complicates DLQ use.

### Cited Findings
- **VERIFIED.** "set the source queue's visibility timeout to at least six times the configuration timeout on your function." With a batch window: "We recommend setting your queue's visibility timeout to six times your Event Function timeout, plus the value of `MaximumBatchingWindowInSeconds`."
  - Lambda validates that the function timeout ≤ the queue visibility timeout when you create or update the ESM. It does not re-check when the function timeout changes later.

  Source: [Lambda SQS ESM configuration](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
- **VERIFIED.** "We recommend setting the `maxReceiveCount` on your source queue's redrive policy to at least 5." — [Lambda SQS ESM configuration](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
- **NEW.** "For standard queues with a redrive policy where `maxReceiveCount` is greater than 3, if a message is received 3 or more times without being deleted, SQS moves it to the back of the queue." — [SQS DLQs](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html)
- **VERIFIED.** The DLQ must be in the same account and Region as the source queue.
  - For standard queues, expiry uses the original enqueue timestamp, which does not change when the message moves to the DLQ: "it is a best practice to always set the retention period of a dead-letter queue to be longer than the retention period of the original queue."
  - For FIFO queues the timestamp resets on the move.
  - The redrive allow policy can restrict a DLQ to up to 10 named source queues.

  Source: [SQS DLQs](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html)
- **VERIFIED.** Message retention defaults to 4 days, with a minimum of 60 s and a maximum of 1,209,600 s (14 days). Visibility timeout defaults to 30 s, with a maximum of 12 hours. — [SQS message quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html)
- **VERIFIED, and 256 KiB is SUPERSEDED.** "The minimum message size is 1 byte (1 character). The maximum is 1,048,576 bytes (1 MiB)." The Extended Client Library (Java/Python) stores up to 2 GB payloads via S3. — [SQS message quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html)
- **Throughput.**
  - Standard queues support a "very high, nearly unlimited number of API calls per second, per action".
  - FIFO without high-throughput mode allows 300 TPS per partition per action, or 3,000 messages/s with batches of 10.
  - FIFO high-throughput mode in Europe (Frankfurt) allows up to 19,000 TPS, or 190,000 messages/s batched.
  - `MessageGroupId` is required on FIFO queues. On standard queues it enables "fair queues".

  Source: [SQS message quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html)
- **FIFO as a Lambda trigger.**
  - Messages in a group are delivered in order. "If your function returns an error, the function attempts all retries on the affected messages before Lambda receives additional messages from the same group."
  - Concurrency is capped by the number of message group IDs or by maximum concurrency, "whichever is lower".

  Source: [Lambda SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html)
  - FIFO batch size is at most 10 (10,000 only in provisioned mode), and a batch window is allowed only in provisioned mode. — [Lambda SQS ESM configuration](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
  - With partial batch responses on FIFO, "your function should stop processing messages after the first failure and return all failed and unprocessed messages in `batchItemFailures`." — [Lambda SQS error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)
  - "Don't use a dead-letter queue with a FIFO queue if you don't want to break the exact order of messages or operations." — [SQS DLQs](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html)

### Inferences
- All three queues should be standard. Ordering is irrelevant for independent images, and FIFO adds limits (batch ≤ 10, no batching window, concurrency = number of groups) without fixing duplicate S3 notifications, which arrive as separate messages.
- The one case for FIFO is the draft's "S3 Vectors + FIFO with one message group" variant for serialising the vector decision. One group means concurrency 1 for `ai-worker-fn`. The ESM `MaximumConcurrency` = 2 floor (Q3) cannot express that.
- Retention plan: source queues 4 days (default) and DLQs 14 days satisfies "DLQ longer than source". With a lifecycle rule expiring `incoming/` after 1 day, though, an object can be deleted while its message is still retryable or sitting in the DLQ. Redrive after day 1 would then find no object. The lifecycle expiry should therefore be at least the source retention, and preferably at least the DLQ retention plus redrive time, as the draft already says. A **1-day expiry contradicts** a 4-day source plus 14-day DLQ retention. This is a design flaw to fix: either raise the expiry to about 15–18 days, or make `gateway-fn` treat `NoSuchKey` as a terminal, logged outcome.
- With `maxReceiveCount` = 5 and the 6× rule, a poison message can take 5 × visibility timeout before it reaches the DLQ. For `ai-worker-fn` with a 60 s timeout (visibility ≥ 360 s) that is about 30 min. This is acceptable for a PoC.

### Gaps
- The date SQS raised the limit from 256 KiB to 1 MiB was not fetched. Only the current 1 MiB value is confirmed.

## Q3. Lambda SQS event source mapping: batch, window, ReportBatchItemFailures, maximum concurrency, scaling, provisioned mode

### Takeaway
The draft's ESM parameters are correct: batch > 10 needs a window ≥ 1 s, maximum concurrency ranges 2–1000, and default scaling starts at 5, adds up to 300 per minute and peaks at 1,250. One feature is new since the draft: **provisioned mode** for SQS ESMs (2–200 minimum / 2–2000 maximum pollers, paid), which cannot be combined with maximum concurrency. The PoC does not need it.

### Cited Findings
- **Batch size and window.**
  - Batch size is up to 10,000 for standard queues and 10 for FIFO (10,000 with provisioned mode). "For a batch size over 10, you must also set the batch window (`MaximumBatchingWindowInSeconds`) to at least 1 second."
  - The batch window is 0–300 s.
  - The batch is limited by the 6 MB synchronous invocation payload, including SQS/Lambda metadata.

  Source: [Lambda SQS ESM configuration](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
- **VERIFIED.** "If you configure reserved concurrency on your function, set a minimum of five concurrent executions to reduce the chance of throttling errors." — [Lambda SQS ESM configuration](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
- **VERIFIED, default scaling.** Lambda "starts processing five batches at a time with five concurrent invocations… increases… by up to 300 more concurrent invokes per minute. The maximum number of invokes that an event source mapping can process simultaneously is 1,250."
  - At low traffic it can scale down to 2 concurrent invokes, "However, this optimization is not available when you enable the maximum concurrency setting."

  Source: [Lambda SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html)
- **VERIFIED, maximum concurrency.**
  - It is set per ESM. The console asks for "a number between 2 and 1,000" and there is no charge for it.
  - "If you have multiple Amazon SQS event sources mapped to one function, each event source can have a separate maximum concurrency setting."
  - "make sure that your function's reserved concurrency is greater than or equal to the total maximum concurrency for all Amazon SQS event sources on the function. Otherwise, Lambda might throttle your messages."

  Source: [Lambda SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html)
- **NEW, provisioned mode.**
  - Minimum 2–200 and maximum 2–2000 event pollers. Each poller handles up to 1 MB/s, 10 concurrent invokes or 10 SQS polling calls per second.
  - It gives "3 times faster scaling and up to 16 times higher processing capacity", adds up to 1,000 concurrency per minute and scales to 100,000 concurrent invocations.
  - "Using provisioned mode incurs additional costs." It is mutually exclusive with maximum concurrency.

  Sources: [Lambda SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html); [Lambda SQS ESM configuration](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
- **VERIFIED, ReportBatchItemFailures.**
  - By default an error returns the whole batch to the queue. With `FunctionResponseTypes=["ReportBatchItemFailures"]` the function returns `{"batchItemFailures":[{"itemIdentifier":"<messageId>"}]}`.
  - "If your function throws an exception, the entire batch is considered a complete failure."
  - When the function returns a response, "Lambda doesn't apply backoff, even if the response reports failed messages". It still backs off on exceptions and timeouts.
  - An empty or null list counts as full success. An invalid JSON response, an empty or null `itemIdentifier`, or an unknown message ID counts as full failure.

  Source: [Lambda SQS error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)
- AWS publishes an official Go example that uses `events.SQSEvent` from `github.com/aws/aws-lambda-go/events` and returns `batchItemFailures`.
  - The Powertools Batch Processor that automates partial responses "is available for Python, Java, Typescript, and .NET". It has no Go version.

  Source: [Lambda SQS error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)

### Inferences
- PoC configuration:
  - `dedup-incoming` and `dedup-results` (Go): batch 10, window 0–1 s, `MaximumConcurrency` sized freely.
  - `dedup-semantic`: batch 1–4 (inference is CPU-bound, and the 6× visibility rule scales with timeout), `MaximumConcurrency` 2–5 to protect the Postgres/pgvector writer.
  - `MaximumConcurrency` cannot go below 2. If the vector decision must be strictly serial, the existing global Postgres advisory lock (`resolve`) still provides it.
- `gateway-fn` should return per-message failures rather than errors, to avoid backoff penalties on the whole ESM. It should also skip already-processed duplicates (idempotency hit) by reporting success.

### Gaps
- Provisioned-mode pricing (per event poller unit) in eu-central-1 was not fetched. It is not needed for the PoC.

## Q4. One Lambda for two queues vs two functions; the Lambda→Lambda anti-pattern

### Takeaway
AWS explicitly supports several SQS ESMs on one function, each with its own maximum concurrency. Reusing `gateway-fn` for `dedup-incoming` and `dedup-results` is therefore legitimate. The Go handler branches on `eventSourceARN`, and reserved concurrency must cover the sum of both maximums. AWS calls synchronous Lambda→Lambda calls an anti-pattern and recommends SQS between functions or Step Functions, which supports the queue-based split.

### Cited Findings
- "You can create multiple event source mappings to process items from multiple queues with a single function." — [Lambda SQS ESM configuration](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)
- Each ESM can have its own maximum concurrency, and reserved concurrency should be ≥ their sum. — [Lambda SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html)
- **VERIFIED, anti-pattern.** For Lambda functions calling Lambda functions, AWS lists these problems:
  - cost: "with Lambda, you pay for the duration of an invocation", including waiting;
  - error handling, which is either thrown up to the parent or needs custom handling;
  - tight coupling: "the availability of the entire workflow is limited by the slowest function";
  - scaling: "the concurrency of all three functions must be equal".

  Recommended alternatives: "an SQS queue between Lambda functions", or Step Functions for complex workflows so "the Lambda functions contain only business logic". — [AWS Lambda Operator Guide: functions calling functions](https://serverlessland.com/content/service/lambda/guides/aws-lambda-operator-guide/functions-calling-functions)
- The draft cites the same content via the AWS Compute Blog post "Operating Lambda: Anti-patterns in event-driven architectures – Part 3". That page could not be extracted in this session, so the Serverless Land operator guide is the verified source.

### Inferences
- **Pros of reusing `gateway-fn`:**
  - one Go binary and deployment;
  - the hash-layer and final-write logic share DynamoDB and S3 code, as they do in the current CLI (`uploadImage`, `retireReplaced`);
  - consistent key schema.
- **Cons of reusing `gateway-fn`:**
  - one IAM role holds the union of permissions (read `incoming/`, write `payloads/` and `metadata/`, delete);
  - one timeout and memory setting for two different workloads;
  - metrics and alarms per path need dimensioning by source;
  - a bad deploy breaks both ends of the pipeline.
- A cleaner alternative is **one Go module, two functions**: the same binary deployed twice (`gateway-ingest-fn`, `gateway-finalize-fn`) with an env var selecting the handler. It keeps the code shared but gives separate roles, timeouts and concurrency. For a PoC with no deployment, either option is defensible. The thesis should name the trade-off.
- `ai-worker-fn` stays separate because of the runtime split (Python + model, container image, large memory) and the need to throttle the Postgres-holding stage independently. That matches the draft's reasoning.

### Gaps
- No AWS document states a preference between "one function with two ESMs" and "two functions". The comparison above is my own reasoning.

## Q5. Orchestration alternatives: Step Functions (Standard/Express, Distributed Map), Lambda durable functions, EventBridge Pipes

### Takeaway
For a three-step, seconds-long, idempotent pipeline, SQS choreography is the cheapest and simplest option, and the only one that keeps the Go gateway. Step Functions Standard gives exactly-once steps and visual history at $0.000025 per state transition (us-east-1). Express is cheaper but at-least-once and capped at 5 min. **Lambda durable functions** are available in eu-central-1 since 18 Dec 2025, but **do not support Go as a managed runtime**. Several of the draft's durable-function claims are now superseded.

### Cited Findings
- **Step Functions types (VERIFIED).**
  - Standard: "Maximum duration One year", exactly-once execution, priced per state transition, execution history kept 90 days, supports Distributed Map.
  - Express: maximum 5 minutes, "Asynchronous Express Workflows: At-least-once… Synchronous Express Workflows: At-most-once", priced by number of executions, duration and memory. Express does not support Distributed Map, `.sync` or `.waitForTaskToken`.

  Source: [Choosing workflow type](https://docs.aws.amazon.com/step-functions/latest/dg/choosing-workflow-type.html)
- **Step Functions pricing (VERIFIED for us-east-1 only).**
  - "The price per state transition in US East (N. Virginia) is $0.000025" (= $0.025 per 1,000, matching the draft), with "4,000 free state transitions per month". Retries count as transitions.
  - Express: "$1.00 per million requests" and "$0.00001667 per GB-second".
  - "Distributed Map costs one state transition per iteration."
  - The page shows no Frankfurt rate.

  Source: [Step Functions pricing](https://aws.amazon.com/step-functions/pricing/)
- **Durable functions: what they are.**
  - Multi-step executions "for up to one year" using checkpoint/replay.
  - "During wait operations, your function suspends without incurring compute charges".
  - Durable functions "Run within Lambda, use standard programming languages", whereas Step Functions offers "native integrations to 220+ services".

  Source: [Lambda durable functions](https://docs.aws.amazon.com/lambda/latest/dg/durable-functions.html)
- **Durable functions: region. The draft is SUPERSEDED** (it said eu-central-1 was not confirmed). The 18 Dec 2025 announcement added 14 regions, including **Europe (Frankfurt)**. — [What's New, Dec 2025](https://aws.amazon.com/about-aws/whats-new/2025/12/lambda-durable-functions-14-additional-regions)
  - A further 16 regions were added on 22 Apr 2026 (London, Paris, Zurich and others). — [What's New, Apr 2026](https://aws.amazon.com/about-aws/whats-new/2026/04/lambda-durable-functions-16-new-regions)
- **Durable functions: runtimes. The draft is SUPERSEDED** (it said only Python 3.13/3.14 and Node.js 22/24). The current managed runtimes are nodejs22.x, nodejs24.x, python3.13, python3.14, java17, java21, java25, dotnet8 and dotnet10, plus OCI container images. — [Supported runtimes for durable functions](https://docs.aws.amazon.com/lambda/latest/dg/durable-supported-runtimes.html)
  - **Conflict on Go.** The overview page says the SDK "is available for JavaScript, TypeScript, Python, Java, Go, Rust, and C# (.NET)" ([Lambda durable functions](https://docs.aws.amazon.com/lambda/latest/dg/durable-functions.html)). The runtimes page lists no Go or `provided.al2023` runtime ([Supported runtimes](https://docs.aws.amazon.com/lambda/latest/dg/durable-supported-runtimes.html)). The April 2026 announcement lists only Python, Node.js and Java ([What's New, Apr 2026](https://aws.amazon.com/about-aws/whats-new/2026/04/lambda-durable-functions-16-new-regions)). Treat Go durable functions as **not confirmed as a managed option**.
- **Durable functions with an ESM. The draft is REFUTED/SUPERSEDED on the "15 minutes" limit.**
  - "Event source mappings invoke durable functions synchronously, waiting for the complete durable execution to finish".
  - "the total durable execution duration cannot exceed the maximum function timeout: 30 minutes for functions running on the default (on-demand) capacity mode, or up to 90 minutes for functions running on Lambda Managed Instances (except Amazon MQ and Amazon DocumentDB…, which remain limited to 15 minutes)".
  - SQS standard and FIFO are supported. Durable functions support DLQs but not Lambda destinations.
  - For longer workflows AWS recommends an "intermediary function" that invokes the durable function asynchronously, with an execution name for idempotency.

  Source: [Durable functions with ESMs](https://docs.aws.amazon.com/lambda/latest/dg/durable-invoking-esm.html)
- AWS's decision guide: choose durable functions when "Your application logic is primarily within Lambda functions". Choose Step Functions when "You're orchestrating multiple AWS services and want native integrations" or need visual workflows. — [Durable functions or Step Functions](https://docs.aws.amazon.com/lambda/latest/dg/durable-step-functions.html)
- Durable functions cannot be an S3 notification target. — [S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html)

### Inferences
- **Choreography with three queues** fits a PoC:
  - each step is idempotent (Q7) and short;
  - Express's at-least-once model brings no extra guarantee over SQS;
  - Standard's exactly-once applies to state transitions, but S3 can still deliver a duplicate event that starts a second execution. Execution-name idempotency (a name derived from `bucket/key/sequencer`) would fix that, at extra cost;
  - the Go gateway stays as is.
- **Rough cost.** At about 6–8 transitions per image, Standard adds about $0.15–0.20 per 1,000 images in us-east-1 (my own arithmetic from $0.000025 per transition). SQS adds a few requests per image (pricing is covered by another researcher). Standard is justifiable only if visual history and exactly-once are thesis goals.
- **Durable functions** would collapse the flow into one Python durable function (steps: hash, embed, decide, finalize). That means rewriting the Go hash layer in Python, because Go is not a confirmed durable runtime. It must still be fed via SQS (S3 cannot target it), and when invoked by an ESM it is bound by the 30-min synchronous limit. This is a valid "described alternative" in the thesis, not a better PoC design.
- A middle ground is S3 → EventBridge → Step Functions Express (Lambda tasks for the Go and Python steps). It keeps both languages, removes two queues and gives per-execution logs. Its cost is at-least-once semantics and a 5-min cap, both acceptable here.

### Gaps
- **EventBridge Pipes** (SQS → enrichment → target) was not researched in this session: no docs fetched. I cannot state its pricing or whether it suits SQS → Step Functions here.
- The exact launch date and general availability of durable functions (the draft says "GA 2 December 2025") was not confirmed. Only the 18 Dec 2025 region expansion (which implies an earlier launch) was fetched.
- Frankfurt prices for Step Functions and durable functions were not found on the pages fetched.
- The 30-min "maximum function timeout" on the durable-ESM page conflicts with the long-standing 15-min Lambda timeout. I did not fetch the Lambda quotas page to check whether the general maximum was raised. Verify this before citing it.

## Q6. S3 checksums: can `gateway-fn` avoid hashing the whole file?

### Takeaway
Only partly. A **single-part `PutObject` with `x-amz-checksum-sha256`** stores a validated full-object SHA-256, which `HeadObject`/`GetObject` (ChecksumMode) or `GetObjectAttributes` can return. Multipart SHA-256 is **composite-only**, so it is not a hash of the file. Without a client-supplied algorithm, S3 stores CRC64NVME, which is not usable as a cryptographic dedup key. The CDC first-chunk hash still needs a (range) read.

### Cited Findings
- Supported algorithms: CRC64NVME, CRC32, CRC32C, SHA-1, SHA-256, MD5, XXHash64, XXHash3, XXHash128 and SHA-512. "The `CRC64NVME` checksum algorithm is the default checksum algorithm used for checksum calculations." — [Checking object integrity](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity.html)
- "Objects that you upload using `PutObject` use the full object checksum type." S3 "independently calculates a checksum… and validates it against the provided checksum value", and rejects the request on mismatch (`BadDigest`). — [Checking object integrity for uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html)
- **Multipart support table** (same source):

  | Algorithm | Full object | Composite |
  |---|---|---|
  | CRC64NVME | Yes | No |
  | CRC32 | Yes | Yes |
  | CRC32C | Yes | Yes |
  | SHA-1 | No | Yes |
  | SHA-256 | No | Yes |
  | MD5 | No | Yes |
  | SHA-512 | No | Yes |
  | XXHash64 / XXHash3 / XXHash128 | No | Yes |

  "Full object checksums in multipart uploads are only available for CRC-based checksums because they can linearize… This type of validation isn't available for other algorithms, such as SHA and MD5." — [Checking object integrity for uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html)
- "If you don't specify a checksum algorithm and the SDK also doesn't calculate a checksum for you, then S3 automatically chooses the CRC-64/NVME (`CRC64NVME`) checksum algorithm." Objects uploaded without a checksum get "the recommended full object CRC-64/NVME". — [Checking object integrity for uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html)
- **Retrieving the checksum.**
  - `GetObject`/`HeadObject` can return checksums.
  - `GetObjectAttributes` returns the object checksum and per-part checksums.
  - `CopyObject` recomputes a full-object checksum, so a multipart object's checksum "might change if you copy it".

  Source: [Checking object integrity for uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html)
- For existing algorithms in multipart uploads, if the algorithm is not specified in `CreateMultipartUpload`, a checksum header in `CompleteMultipartUpload` "is currently accepted but not validated or stored". — [Checking object integrity for uploads](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html)

### Inferences
- **PoC option:** require clients to upload single-part with `ChecksumAlgorithm=SHA256`.
  - `gateway-fn` can then call `HeadObject` with `ChecksumMode=ENABLED` and read `ChecksumSHA256` (base64; convert to hex to match the existing `FULL#<hex>` keys) instead of streaming the file for the full hash.
  - The value is server-validated, so it can be trusted.
  - Images ≤ 5 GB fit single-part PUT.
  - Fallback: if `ChecksumSHA256` is absent (multipart or another algorithm), compute it by reading the object.
- The first-CDC-chunk SHA-256 (`CHUNK#`) cannot come from S3 metadata. `gateway-fn` needs a ranged `GetObject` for the first bytes (up to the chunker's maximum chunk size). In the current chain the full hash runs only when chunk candidates exist, so the HeadObject shortcut saves the full read only on that path.
- `ai-worker-fn` must read the whole image anyway, so total S3 GET volume per non-duplicate image stays at about one full read plus a ranged read.
- CRC64NVME is non-cryptographic. It should not replace SHA-256 as the bit-identity key, though it could serve as a cheap pre-filter. That is my own reasoning, not an AWS statement.

### Gaps
- Whether S3 event notifications carry checksum values: they do not appear in the documented event structure, which has only `eTag`, `size`, `versionId` and `sequencer` ([S3 event message structure](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-content-structure.html)). A HeadObject call is therefore required.

## Q7. Idempotency: Powertools (Python, Go?), DynamoDB conditional writes, TTL

### Takeaway
Powertools for AWS Lambda exists for Python, TypeScript, Java and .NET, but **not Go**. `ai-worker-fn` (Python) can use the idempotency and batch utilities. `gateway-fn` must hand-roll a DynamoDB conditional `PutItem` (`attribute_not_exists(PK)`) keyed on `bucket/key/sequencer`. The draft is correct on this point.

### Cited Findings
- **VERIFIED, no Go Powertools.** The `aws-powertools` GitHub organisation has `powertools-lambda-python`, `-typescript`, `-java` and `-dotnet`, and no `powertools-lambda-go`. — [aws-powertools on GitHub](https://github.com/aws-powertools)
- AWS docs describe the Powertools Batch Processor as "available for Python, Java, Typescript, and .NET". — [Lambda SQS error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)
- AWS recommends Powertools idempotency for the intermediary function in front of a durable function, and an execution name for idempotent starts. — [Durable functions with ESMs](https://docs.aws.amazon.com/lambda/latest/dg/durable-invoking-esm.html)
- Step Functions Standard "Automatically returns an idempotent response on starting an execution with the same name as a currently-running workflow". Express does not manage idempotency automatically. — [Choosing workflow type](https://docs.aws.amazon.com/step-functions/latest/dg/choosing-workflow-type.html)
- **UNVERIFIED in this session** (from the draft, citing [Powertools Python Idempotency](https://docs.aws.amazon.com/powertools/python/latest/utilities/idempotency/)): the utility keeps DynamoDB records with `INPROGRESS`/`COMPLETE`/`EXPIRED` status, expires them after 1 hour by default, selects the key with JMESPath, and `register_lambda_context` handles timeouts.

### Inferences
- SQS `messageId` is not a valid idempotency key for S3-originated duplicates: each duplicate S3 notification becomes a new SQS message. Key on `bucket/key/sequencer`, plus `versionId` if versioning is on.
- **`gateway-fn` (Go) pattern:**
  1. `PutItem PK=IDEMP#<bucket/key/seq>` with `ConditionExpression attribute_not_exists(PK)`, `status=INPROGRESS`, `expires_at` (TTL attribute) about 2× the DLQ retention.
  2. On `ConditionalCheckFailedException`: if `COMPLETE`, ack the message (do not report it as a failure); if `INPROGRESS` and not stale, report it as a failure to retry later.
  3. On finish, update the status to `COMPLETE`.
- For `dedup-results`, key on the same id plus the stage (`FINAL#…`).
- The draft's "decision row in the same Postgres transaction" for `ai-worker-fn` is the right fix for commit-then-crash-before-SendMessage. No AWS service solves that cross-system gap.

### Gaps
- DynamoDB `attribute_not_exists` and TTL semantics (TTL deletion is asynchronous and best-effort) were not re-fetched in this session. Cite the [DynamoDB condition expressions](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Expressions.ConditionExpressions.html) and [TTL](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/TTL.html) pages after verifying them.
- I found no Go equivalent of Powertools idempotency from AWS. Third-party Go libraries were not evaluated.

## Q8. Go on Lambda: runtime and libraries

### Takeaway
`go1.x` is deprecated. Go functions run on the OS-only `provided.al2023` runtime (deprecation scheduled for 30 Jun 2029) or `provided.al2`. They use `github.com/aws/aws-lambda-go` (`lambda`, `events`, `lambdacontext`) and AWS SDK for Go v2. The handler for SQS takes `events.SQSEvent`.

### Cited Findings
- "The Go 1.x managed runtime for Lambda is deprecated. If you have functions that use the Go 1.x runtime, you must migrate your functions to `provided.al2023` or `provided.al2`."
  - Benefits named: arm64 (Graviton), smaller binaries, faster invokes. "No code changes are required for this migration."

  Source: [Building Lambda functions with Go](https://docs.aws.amazon.com/lambda/latest/dg/lambda-golang.html)
- `provided.al2023` runs on Amazon Linux 2023. Its deprecation date is Jun 30, 2029, function creation is blocked from Jul 31, 2029, and updates are blocked from Aug 31, 2029. — [Building Lambda functions with Go](https://docs.aws.amazon.com/lambda/latest/dg/lambda-golang.html)
- Libraries:
  - AWS SDK for Go v2;
  - `aws-lambda-go/lambda`, the handler programming model;
  - `aws-lambda-go/lambdacontext`;
  - `aws-lambda-go/events`, "type definitions for common event source integrations";
  - `aws-lambda-go/cmd/build-lambda-zip`, for building zips on Windows.

  Source: [Building Lambda functions with Go](https://docs.aws.amazon.com/lambda/latest/dg/lambda-golang.html)
- The official ReportBatchItemFailures sample uses `func handler(ctx context.Context, sqsEvent events.SQSEvent) (map[string]interface{}, error)` with `lambda.Start(handler)`. — [Lambda SQS error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)
- Recursive loop detection for Go requires SDK for Go V2 1.57.0 or later. — [Lambda recursive loop detection](https://docs.aws.amazon.com/lambda/latest/dg/invocation-recursion.html)

### Inferences
- The S3 notification arrives as the SQS message *body* (a JSON string). `gateway-fn` must `json.Unmarshal(record.Body, &events.S3Event{})`. The `events.S3Event` type name is assumed from the aws-lambda-go `events` package and was not separately fetched.
- `build-lambda-zip` matters here because the author develops on Windows.
- The existing `internal/dedup` chain can be reused behind a Lambda handler adapter. The `internal/storage/storagetest` fakes keep unit tests runnable without AWS.

### Gaps
- `events.S3Event` and `events.SQSBatchResponse` were not confirmed from the aws-lambda-go source in this session.

## Summary of verdicts on the draft report

| Draft claim | Verdict | Source |
|---|---|---|
| S3 can't target FIFO; EventBridge needed | VERIFIED | [S3 destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html) |
| At-least-once, seconds to over a minute | VERIFIED | [S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html) |
| Prefix filter as loop guard | VERIFIED | same |
| Recursion detection about 16 calls, includes S3 | VERIFIED (date not checked) | [Lambda recursion](https://docs.aws.amazon.com/lambda/latest/dg/invocation-recursion.html) |
| Visibility ≥ 6× timeout + batching window | VERIFIED | [Lambda SQS ESM](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html) |
| `maxReceiveCount` ≥ 5 | VERIFIED | same |
| Retention 4 d default / 14 d max; DLQ longer than source | VERIFIED | [SQS quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html), [SQS DLQ](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html) |
| Batch > 10 needs window ≥ 1 s | VERIFIED (window range is 0–300 s) | [Lambda SQS ESM](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html) |
| Max concurrency 2–1000; reserved ≥ sum of ESM maximums | VERIFIED | [Lambda SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html) |
| Scaling: 5 → +300/min → 1,250 | VERIFIED; provisioned mode is new | same |
| SQS message 1 MiB | VERIFIED (256 KiB superseded) | [SQS quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html) |
| Lambda→Lambda anti-pattern; use SQS or Step Functions | VERIFIED | [Operator Guide](https://serverlessland.com/content/service/lambda/guides/aws-lambda-operator-guide/functions-calling-functions) |
| Step Functions Standard $0.025/1k transitions; Express $1/M + $0.00001667/GB-s | VERIFIED (us-east-1 only) | [SFN pricing](https://aws.amazon.com/step-functions/pricing/) |
| Durable functions with ESM limited to 15 min | **REFUTED/SUPERSEDED**: now 30 min (90 on Managed Instances; 15 only for MQ/DocumentDB) | [Durable + ESM](https://docs.aws.amazon.com/lambda/latest/dg/durable-invoking-esm.html) |
| Durable runtimes are only Python 3.13/3.14 and Node 22/24 | **SUPERSEDED**: plus Java 17/21/25 and .NET 8/10; Go not a managed option (docs conflict) | [Durable runtimes](https://docs.aws.amazon.com/lambda/latest/dg/durable-supported-runtimes.html) |
| Durable in eu-central-1 not confirmed | **SUPERSEDED**: Frankfurt available since 18 Dec 2025 | [What's New Dec 2025](https://aws.amazon.com/about-aws/whats-new/2025/12/lambda-durable-functions-14-additional-regions) |
| Durable GA 2 Dec 2025 | UNVERIFIED | — |
| Powertools idempotency is Python-only here; Go needs a hand-rolled version | VERIFIED (no Go Powertools at all) | [aws-powertools GitHub](https://github.com/aws-powertools) |
| `sequencer` orders events per key; use it as the idempotency key | VERIFIED (PUT/DELETE only; left-pad compare; not across keys) | [S3 event structure](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-content-structure.html) |
| Lifecycle 1-day expiry on `incoming/` (prompt) vs "expiry > DLQ retention + redrive" (draft) | **INCONSISTENT**: 1 day is shorter than the 4-day source and 14-day DLQ retention | inference from [SQS quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html) |
