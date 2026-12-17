# Hosting CPU inference of SSCD (ResNet-50 TorchScript) on AWS, eu-central-1

Scope: where to run `ai-worker-fn` (SSCD `sscd_disc_mixup`, ResNet-50, 512-d, PyTorch CPU, Python, plus a cheap quality score). The draft at `C:/Users/Kacper/Downloads/Architektura deduplikacji obrazów w AWS.md` (section "Lambda z obrazem kontenera jest tańsza od stałego endpointu przy ruchu skokowym", the hosting table and the "Proxy Lambda" section) was checked claim by claim. State as of 18 Dec 2026. Prices for eu-central-1 come from the public AWS Price List bulk API (offer files published 2026-12-10), downloaded during this research.

Naming note: in late-2026 AWS documentation the classic Lambda function is called a "Lambda Event Function" (Lambda (default) compute type). It sits beside new 2026 products: Lambda Managed Instances, Lambda Web Functions and Lambda MicroVMs ([Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)).

## 1. Lambda limits, CPU allocation, architecture and price in eu-central-1

### Takeaway
SSCD fits Lambda comfortably: 128 to 10,240 MB of memory, 1 vCPU at 1,769 MB, 10 GB container images and 512 MB to 10 GB of `/tmp`. The draft's "15 minutes" timeout is **superseded**: since 19 Nov 2026 on-demand functions can run for 30 minutes. In Frankfurt, x86 compute costs the same as in us-east-1 (0.0000166667 USD/GB-s) and arm64 costs 20% less.

### Cited Findings
- **Verified.** Memory is "128 MB to 10,240 MB, in 1-MB increments". "Lambda allocates CPU power in proportion to the amount of memory configured… At 1,769 MB, a function has the equivalent of one vCPU." — [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html); [Configure memory](https://docs.aws.amazon.com/lambda/latest/dg/configuration-memory.html) adds "(one vCPU-second of credits per second)".
- **Not confirmed in current docs.** The 6 vCPU maximum is **not stated** on the current quotas or memory pages. The draft's only source for it is the 2020 What's New post ([What's New 2020](https://aws.amazon.com/about-aws/whats-new/2020/12/aws-lambda-supports-10gb-memory-6-vcpu-cores-lambda-functions)), which was not re-fetched here. Cite it as a 2020 announcement, not as a current documented quota.
- **Verified.** Container image code package size: "10 GB (maximum uncompressed image size, including all layers)". Container images are stored in ECR under ECR quotas. — [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)
- **Verified.** `/tmp`: "Between 512 MB and 10,240 MB, in 1-MB increments". Synchronous payload: 6 MB request and 6 MB response. Asynchronous payload: 1 MB. Processes/threads: 1,024. File descriptors: 1,024. — [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)
- **Refuted / superseded: 15-minute timeout.** The function timeout is now "1,800 seconds (30 minutes)". Lambda Managed Instances allow up to 5,400 s (90 min) for asynchronous and ESM invocations — [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html). AWS announced the 30-minute limit for on-demand Event Functions on 19 Nov 2026 — [AWS Compute Blog: Announcing 30-minute timeout](https://aws.amazon.com/blogs/compute/announcing-30-minute-timeout-for-on-demand-aws-lambda-event-functions/). The blog body could not be fetched; the date comes from search results and [aws-news.com mirror](https://aws-news.com/article/2026-11-19-aws-lambda-now-supports-a-30-minute-timeout-for-on-demand-event-functions). The 90-minute LMI timeout dates from Sep 2026 — [What's New](https://aws.amazon.com/about-aws/whats-new/2026/09/aws-lambda-90-minute-function/).
- The developer guide still says Lambda "is best-suited for short invocations that last one second or less" — [Event-driven architectures](https://docs.aws.amazon.com/lambda/latest/dg/concepts-event-driven-architectures.html).
- **eu-central-1 prices (Price List API, `EUC1-*` usage types, publicationDate 2026-12-10)** — [Lambda pricing](https://aws.amazon.com/lambda/pricing/); [Price List offer file](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-central-1/index.json):
  - x86 duration: 0.0000166667 USD/GB-s for the first 6 bn GB-s per month (tier 2: 0.000015, tier 3: 0.0000133334).
  - arm64 duration: 0.0000133334 USD/GB-s for the first 7.5 bn GB-s (tier 2: 0.0000120001, tier 3: 0.0000106667).
  - Requests: 0.20 USD per million (x86 and arm64).
  - Provisioned concurrency: 0.0000050147 USD/GB-s idle (x86) and 0.0000040118 (arm64). PC duration: 0.0000117011 (x86) and 0.0000093609 (arm64). These are **higher than us-east-1**, where the pricing page example uses 0.0000041667 and 0.0000097222.
  - SnapStart cache: 0.0000015046 USD/GB-s. SnapStart restore: 0.0001397998 USD/GB.
  - Free tier: 400,000 GB-s and 1 million requests per month. The free tier does not apply to functions with provisioned concurrency ([Lambda pricing](https://aws.amazon.com/lambda/pricing/)).
- The pricing page shows US East (N. Virginia) examples, not Frankfurt — [Lambda pricing](https://aws.amazon.com/lambda/pricing/). The draft's us-east-1 x86 rate is therefore numerically identical to the Frankfurt rate.
- Init time on cold starts is billed: "You are charged for this time" — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html), which links to [AWS Lambda standardizes billing for INIT phase](https://aws.amazon.com/blogs/compute/aws-lambda-standardizes-billing-for-init-phase/).
- Compute Optimizer memory recommendations support only x86_64 functions — [Configure memory](https://docs.aws.amazon.com/lambda/latest/dg/configuration-memory.html).
- AWS suggests the open-source AWS Lambda Power Tuning tool to find the right memory size — [Configure memory](https://docs.aws.amazon.com/lambda/latest/dg/configuration-memory.html).

### Inferences
- Per-image cost check (own calculation, Frankfurt x86 tier 1): 3,072 MB × 0.5 s = 1.5 GB-s, which gives 1.5 × 0.0000166667 ≈ 0.000025 USD per image, or 0.025 USD per 1,000 images plus 0.0002 USD in requests. The draft's 0.025 USD per 1,000 is therefore also correct for eu-central-1. The 0.5 s duration remains an assumption.
- arm64 is 20% cheaper per GB-s. It pays off only if PyTorch CPU kernels on Graviton run SSCD within about 1.25× of the x86 duration. This has to be measured (see Gaps).
- With a 30-minute timeout, the SQS visibility-timeout rule (≥ 6 × function timeout) matters if the timeout is raised. For SSCD the function timeout should stay at seconds to tens of seconds anyway.

### Gaps
- Arm64 versus x86 PyTorch CPU performance for ResNet-50 on Lambda: no AWS or PyTorch source was found in this pass.
- Ephemeral storage price in Frankfurt was not extracted. It matters only above 512 MB.
- Whether `os.cpu_count()` inside Lambda reflects the memory-proportional vCPU share was not found in AWS docs. This matters for `torch_threads_for()` in `services/ai_worker/embeddings/sscd.py`.

## 2. Lambda SnapStart: runtimes, container images, region, pricing

### Takeaway
As of Dec 2026, SnapStart supports Java 11+, Python 3.12+ and .NET 8+, both for .zip packages and **for container images** (GA 2 Sep 2026). It is available in eu-central-1. For Python it costs 0.0000015046 USD/GB-s for the cache (≈ 11.9 USD/month for one 3 GB version) plus 0.00014 USD/GB per restore. It cannot be combined with provisioned concurrency, EFS, S3 Files or `/tmp` > 512 MB. Most of the draft's claims are verified. The claim about architectures is not confirmed.

### Cited Findings
- **Verified.** "SnapStart supports the following Lambda managed runtimes and the corresponding AWS Lambda base images across ZIP and container image deployment format: Java 11 and later, Python 3.12 and later, .NET 8 and later". Node.js, Ruby and OS-only runtimes are not supported as managed runtimes. — [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html)
- **Verified.** "SnapStart does not support provisioned concurrency, Amazon EFS, Amazon S3 Files, or ephemeral storage greater than 512 MB." SnapStart works only on published versions and aliases, not on `$LATEST`. — [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html)
- **Verified.** Region: "available in all commercial Regions except Asia Pacific (New Zealand) and Asia Pacific (Taipei)", so eu-central-1 is included. — [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html); [What's New: SnapStart for container images](https://aws.amazon.com/about-aws/whats-new/2026/07/aws-lambda-snapstart-container/)
- **Verified (date).** The What's New post is dated **Sep 2, 2026**, although its URL path says `2026/07`. It promises startup "from several seconds to as low as sub-second" and names ML inference as a use case. — [What's New](https://aws.amazon.com/about-aws/whats-new/2026/07/aws-lambda-snapstart-container/). The Compute Blog "Get started with AWS Lambda SnapStart for container images" is dated 6 Oct 2026 according to the [aws-news.com mirror](https://aws-news.com/article/2026-10-06-get-started-with-aws-lambda-snapstart-for-container-images). The blog body could not be fetched (the page rendered navigation only), so the date is from a secondary source.
- **Not confirmed: "x86_64 and arm64".** The What's New post does not mention architectures, and the SnapStart docs page fetched here does not list them. Treat this claim as unverified.
- Container images built on AWS base images for Java 11+, Python 3.12+ and .NET 8+ get the SnapStart lifecycle coordinated by Lambda. Custom base images, custom runtime interface clients, and the provided.al2023, Node.js and Ruby base images must either implement `/runtime/restore/next` with hooks, or add `LABEL com.amazonaws.lambda.feature.snapstart="Allow"`. "If your container image neither implements the /restore/next API nor includes the label, version publish will fail." — [SnapStart hooks for container images](https://docs.aws.amazon.com/lambda/latest/dg/snapstart-runtime-hooks-custom.html)
- Init plus before-snapshot hooks have a combined timeout of `max(function_timeout, 130 seconds)`. Exceeding it fails `PublishVersion`. — [SnapStart hooks for container images](https://docs.aws.amazon.com/lambda/latest/dg/snapstart-runtime-hooks-custom.html)
- The Restore phase (runtime load plus after-restore hooks) must finish within 10 s, otherwise `SnapStartTimeoutException` is raised. — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html)
- Caveat for the use case: "SnapStart works best when used with function invocations at scale. Functions that are invoked infrequently might not experience the same performance improvements." — [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html)
- Uniqueness: state created during init (random seeds, unique IDs) is shared across restored environments. Network connections made during init are not guaranteed after restore. — [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html)
- Pricing:
  - Caching is charged per GB of configured memory, for a minimum of 3 hours, for every published version with SnapStart, for as long as the version stays active. Restoration is charged per restore by memory size. Java managed runtimes have no SnapStart charge. — [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html)
  - Frankfurt rates: cache 0.0000015046 USD/GB-s, restore 0.0001397998 USD/GB — [Price List offer file](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-central-1/index.json).
  - The pricing page does not separately mention container images for SnapStart — [Lambda pricing](https://aws.amazon.com/lambda/pricing/).
  - Duration charges for SnapStart functions include init code, runtime load and hook time. Charges also apply when Lambda re-runs init to patch snapshots. — [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html)

### Inferences
- Draft check: 3 GB × 0.0000015046 × 2,628,000 s (730 h) ≈ **11.86 USD/month per active version**. The draft's "≈ 11.9 USD" is correct, and the Frankfurt rate is identical. Each cold restore at 3 GB costs ≈ 0.00042 USD.
- The current `services/ai_worker` image is a uv-built Python image, not an AWS base image. To use SnapStart without writing hooks, the PoC should base `ai-worker-fn` on `public.ecr.aws/lambda/python:3.12` or later. The alternative is to add the `Allow` label and accept no hooks.
- On snapshot uniqueness for SSCD: the torch thread count and any connection opened during init are captured in the snapshot. The DB connection must be opened in the handler or an after-restore hook, or Data API must be used. Inference is deterministic, so shared RNG state does not matter for correctness.
- With bursty, low traffic, AWS itself warns that infrequently invoked functions gain less from SnapStart. The thesis should present it as an option to measure, not a guaranteed sub-second start.

### Gaps
- No published measurement was found of SnapStart restore time for a PyTorch-sized (≈1–2 GB) Python container image.
- Supported CPU architectures for SnapStart container images are not stated in the fetched sources.

## 3. Container-image cold starts, the 10 s init limit and provisioned concurrency

### Takeaway
On-demand init is limited to 10 s. If init exceeds it, Lambda retries init at the first invocation under the function timeout, so a slow `import torch` plus model load does not fail outright, but it adds latency and is billed. Provisioned concurrency, SnapStart and Managed Instances get a longer init budget. Lambda loads container images lazily at block level (USENIX ATC'23). No AWS-published cold-start figure for PyTorch images was found.

### Cited Findings
- "The Init phase is limited to 10 seconds. If all three tasks do not complete within 10 seconds, Lambda retries the Init phase at the time of the first function invocation with the configured function timeout." — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html)
- "The 10-second timeout doesn't apply to functions that are using provisioned concurrency, SnapStart, or Lambda Managed Instances… The time limit is 130 seconds or the configured function timeout (maximum 900 seconds, even if the function timeout is longer), whichever is higher." — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html)
- These limits are the same for container images and .zip packages. The docs do not distinguish between them. — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html)
- General cold-start statement: "Cold starts typically occur in under 1% of invocations. The duration of a cold start varies from under 100 ms to over 1 second." Cold-start time is billed. — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html)
- Provisioned concurrency "is the recommended solution to ensure the lowest possible latency" and keeps environments "ready to respond in double-digit milliseconds". — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html); [SnapStart docs](https://docs.aws.amazon.com/lambda/latest/dg/snapstart.html)
- Container images are delivered by a system combining "caching, deduplication, convergent encryption, erasure coding, and block-level demand loading", with start-up times "as low as 50ms". — [Brooker et al., On-demand Container Loading in AWS Lambda, USENIX ATC 2023](https://www.usenix.org/conference/atc23/presentation/brooker)
- Static initialization (imports, model loading) is "the largest contributor of latency before function execution". Package size and the amount of init work drive it. — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html)
- The draft says, citing the Compute Blog, that baking model weights into the image gives the lowest latency compared with S3 or EFS ([AWS Compute Blog: storage mechanisms for ML inferencing](https://aws.amazon.com/blogs/compute/choosing-between-storage-mechanisms-for-ml-inferencing-with-aws-lambda)). **Not re-verified**: the blog body did not render in this pass.

### Inferences
- Draft check: "seconds; with SnapStart below a second" is consistent with AWS wording. The figures have to come from CloudWatch `Init Duration` (or `Restore Duration` with SnapStart) measured on the real image.
- Cost of keeping one 3 GB environment warm with provisioned concurrency in Frankfurt (own calculation): 3 × 0.0000050147 × 2,628,000 ≈ **39.5 USD/month**, before duration charges. That is more than SnapStart caching (≈ 11.9 USD) and more than one Fargate ARM task (≈ 33 USD, see section 6).
- Provisioned concurrency and SnapStart are mutually exclusive, so the thesis should present them as two alternative mitigations.

### Gaps
- No AWS-documented typical `Init Duration` for a PyTorch CPU container (torch ≈ 700 MB to 1 GB installed) was found. Third-party benchmarks were not collected.

## 4. Lambda Managed Instances (LMI)

### Takeaway
LMI (re:Invent 2025, expanded to nearly all commercial regions in June 2026, including Frankfurt by exclusion) runs Lambda functions on EC2 instances in the customer's VPC. Pricing is the EC2 price plus a 15% management fee. By default it launches 3 instances and does not scale to zero. AWS positions it for steady, high-volume traffic, so it does not fit a bursty, low-volume PoC.

### Cited Findings
- LMI runs "Lambda Event Functions on your current-generation Amazon EC2 instances, including the latest Graviton and GPU-accelerated instances". Customers can use EC2 Savings Plans and Reserved Instances. — [LMI docs](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances.html)
- A capacity provider (with VPC configuration) must be created first. "It launches three instances by default for AZ resiliency and starts three execution environments before marking your function version ACTIVE." — [LMI docs](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances.html)
- Scaling: "Scales asynchronously based on CPU resource utilization and multi-concurrency saturation. Without traffic, scales to the minimum number of execution environments you configure." Default Lambda, by contrast, "Scales to zero without traffic". LMI is "Ideal for steady-state workloads without unexpected traffic spikes… scale to handle traffic doubling within five minutes by default." — [LMI docs](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances.html)
- Multi-concurrency: one execution environment handles several invocations at once, so "thread safety, state management, and context isolation must be handled differently". — [LMI docs](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances.html)
- Pricing: "EC2-based pricing with a 15% management fee on top of the EC2 instance cost". The fee is 9.75% for GPU G-series instance types. Requests cost 0.20 USD per million. EC2 discounts do not apply to the fee. — [LMI docs](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances.html); [Lambda pricing](https://aws.amazon.com/lambda/pricing/). The Frankfurt request rate of 0.0000002 USD is confirmed in the [Price List offer file](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-central-1/index.json).
- Regions: on June 8, 2026, LMI became available "in all commercial AWS Regions" except Israel (Tel Aviv), Middle East (Bahrain), Middle East (UAE) and Asia Pacific (Auckland). Frankfurt is not named explicitly, but it is not excluded. — [What's New 2026-06](https://aws.amazon.com/about-aws/whats-new/2026/06/aws-lambda-managed-instances-region-expansion/)
- LMI init is not subject to the 10 s on-demand limit — [Execution environment lifecycle](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtime-environment.html). The timeout is up to 90 min for asynchronous and ESM invocations — [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html).

### Inferences
- Draft check: "3 instances by default + 15% fee" and "Frankfurt since June 2026" are **verified**. The figure "3 × m7g.xlarge ≈ 411 USD/month" was **not re-verified** for eu-central-1, because the EC2 rate was not fetched. It is plausible for us-east-1 on-demand.
- The multi-concurrency model conflicts with the worker's single global PyTorch thread pool and the advisory-lock design. Even apart from cost, LMI would need code changes. It is a "high, steady traffic" growth path, not the PoC baseline.

### Gaps
- Frankfurt on-demand EC2 price for the m7g/c7g/c7i classes was not fetched, so no Frankfurt LMI monthly figure is given.
- Whether the minimum of 3 instances can be lowered to 1 (for example in a capacity provider scaling configuration) was not checked on the capacity-provider page.

## 5. SageMaker Serverless Inference and Async Inference

### Takeaway
SageMaker Serverless Inference is **still offered** (no deprecation notice found). It is available in Frankfurt and is CPU-only, with 1–6 GB of memory, a 10 GB container image, at most 200 concurrent invocations per endpoint, and no VPC configuration. It can scale to zero, has cold starts, and offers provisioned concurrency. For SQS-driven processing it only adds a hop (a Lambda or other consumer still has to call `InvokeEndpoint`).

### Cited Findings
- Still a live product, "generally available in 21 AWS Regions" including Europe (Frankfurt). It scales "down to 0" when there are no requests. — [Serverless Inference docs](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints.html)
- No deprecation: no sunset notice for Serverless Inference was found. AWS's June 2026 sunset list names other SageMaker components (for example Profiler, Ground Truth Plus, Studio Lab). — [AWS Service Availability Updates 2026-06](https://aws.amazon.com/about-aws/whats-new/2026/06/aws-service-availability/); [Services in Sunset](https://docs.aws.amazon.com/general/latest/gr/sunset_services.html). This rests on search snippets; the full sunset table was not read.
- Memory: 1024–6144 MB in 1 GB steps, with vCPUs proportional to memory. Each endpoint gets 5 GB of ephemeral disk. The container image can be at most 10 GB. AWS recommends one worker and one model copy per container. — [Serverless Inference docs](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints.html)
- Concurrency: up to 200 per endpoint and 50 serverless endpoints per Region. The account total is 1,000 in Frankfurt (and in N. Virginia, Ohio, Oregon, Singapore, Sydney, Tokyo and Ireland). — [Serverless Inference docs](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints.html)
- Not supported: "GPUs, AWS marketplace model packages, private Docker registries, Multi-Model Endpoints, VPC configuration, network isolation, data capture, multiple production variants, Model Monitor, and inference pipelines". — [Serverless Inference docs](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints.html)
- Cold start: "depends on your model size, how long it takes to download your model, and the start-up time of your container". It can be monitored with the `OverheadLatency` metric and mitigated with provisioned concurrency. — [Serverless Inference docs](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints.html)
- SageMaker states that "Serverless Inference integrates with AWS Lambda". — [Serverless Inference docs](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints.html)

### Inferences
- Draft check: "1–6 GB, no GPU, no VPC configuration" is **verified**. The draft's verdict ("an extra call with no functional gain") follows. SSCD needs only about 1–3 GB, so the 6 GB cap is not the problem; the extra hop is.
- Lambda gives up to 10 GB of memory with the same CPU-only constraint. Serverless Inference therefore has no compute advantage for SSCD.

### Gaps
- The draft's "4 MB payload, 60 s per `/invocations`" ([Invoke](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints-invoke.html)) was **not re-verified** in this pass.
- The Async Inference limits (1 GB input, 1 h processing, scale-to-zero taking minutes) were **not re-verified**. Neither was the SageMaker real-time price of 0.204 USD/h for ml.c5.xlarge, which is probably the us-east-1 rate.
- No Frankfurt Serverless Inference GB-s price was extracted.

## 6. ECS Fargate (CPU) with SQS-based scaling

### Takeaway
Fargate can run `services/ai_worker` almost unchanged as a long-running SQS consumer. It costs ≈ 41 USD/month (x86) or ≈ 33 USD/month (ARM) for one always-on 1 vCPU / 2 GB task **in Frankfurt**, about 15% more than the draft's us-east-1 figures. The AWS queue-scaling pattern (backlog per task) assumes at least one running task. Scaling out from zero needs a separate alarm on queue depth.

### Cited Findings
- Frankfurt Fargate on-demand rates (Linux) — [Price List offer file, AmazonECS eu-central-1](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonECS/current/eu-central-1/index.json); [Fargate pricing](https://aws.amazon.com/fargate/pricing/):
  - x86: 0.04656 USD per vCPU-hour and 0.00511 USD per GB-hour.
  - ARM: 0.03725 USD per vCPU-hour and 0.00409 USD per GB-hour.
  - Ephemeral storage: 0.000132 USD per GB-hour.
- ECS queue-based scaling recommends "backlog per task" = `ApproximateNumberOfMessagesVisible` / `RunningTaskCount`, computed with metric math. `RunningTaskCount` requires Container Insights. The AWS CLI example registers `--min-capacity 1`. Step scaling with a high-resolution (10 s) queue metric can react faster than "the default one-minute resolution". Task scale-in protection keeps a task that is processing a message from being stopped. — [ECS queue scaling](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-autoscaling-queue.html)

### Inferences
- Draft check (own calculation, 730 h): x86 is (0.04656 + 2 × 0.00511) × 730 ≈ **41.5 USD/month** and ARM is (0.03725 + 2 × 0.00409) × 730 ≈ **33.2 USD/month** in Frankfurt. The draft's 36 and 28.8 USD match us-east-1 and should be relabelled or replaced.
- "Backlog per task requires a minimum of 1 task": this is **consistent with, but not literally stated in** the doc. The metric divides by `RunningTaskCount`, which is undefined at 0 tasks, and the example uses min-capacity 1. Scale-from-zero needs a step-scaling alarm on `ApproximateNumberOfMessagesVisible > 0`. Latency from zero is then the alarm period plus Fargate task provisioning plus image pull plus `import torch` and the model load.

### Gaps
- No AWS-documented Fargate task startup time (provisioning plus image pull) was found in this pass.

## 7. ResNet-50 CPU latency and PyTorch threads versus Lambda vCPUs

### Takeaway
At batch 1, published ResNet-50 CPU latencies range from about 25 ms on a modern many-core Xeon to about 200 ms on an old 4-core Xeon. Oversubscribing threads beyond the physical cores roughly halves throughput. On Lambda (1 vCPU at 1,769 MB), SSCD at 288 px should therefore take on the order of 100–300 ms. That range is an inference, not a measurement, and the project's own laptop measurement (153.8 ms) is the better anchor until CloudWatch data exists.

### Cited Findings
- GDEV-AI (arXiv 2602.16858, PyTorch 1.10.1 CPU, batch 1; input resolution not stated) — [GDEV-AI, arXiv:2602.16858](https://arxiv.org/html/2602.16858v1):
  - ResNet-50 median latency is about 24.8 ms (P99 about 25.0 ms) on an Intel Xeon 6521P (Granite Rapids, 24 cores). The paper also reports about 23 ms single-threaded.
  - It is about 210 ms (P99 about 212 ms) on a Xeon E5-2403 v2 (4 cores, 1.8 GHz).
  - At 48 threads on 24 physical cores, ResNet-50 throughput fell from 230.98 to 116.24 images per second, which the authors attribute to context switching and cache contention.
  - On the 4-core Xeon, multithreaded speedup peaked at 3.28× with 4 threads.
- A Towards Data Science article reports 22.76 samples/s for ResNet-50 at batch 1 with PyTorch 2.8 CPU on an Intel Xeon AMI, which is about 44 ms per image. The CPU model is not specified. — [Towards Data Science: Optimizing PyTorch inference on CPU](https://towardsdatascience.com/optimizing-pytorch-model-inference-on-cpu/) (secondary source; lower weight)
- Lambda CPU is proportional to memory, with 1 vCPU at 1,769 MB — [Configure memory](https://docs.aws.amazon.com/lambda/latest/dg/configuration-memory.html).
- Project fact: the worker resizes to a shortest side of 288 px (`services/ai_worker/const/sscd.py`, `SSCD_INPUT_SHORTEST_SIDE = 288`). It sets `torch.set_num_threads()` from `torch_threads_for(cpus, concurrent, override)` (`services/ai_worker/embeddings/sscd.py`), which can be overridden with `AI_WORKER_TORCH_THREADS`.

### Inferences
- At a 288 px shortest side, the compute is roughly (288/224)² ≈ 1.65× the standard 224×224 ResNet-50 workload for square inputs (own estimate). Combined with roughly 1 to 1.7 vCPU at 1,769–3,008 MB, the expected range is about 100–300 ms per image. Measure it with `Duration` at 1,769, 3,008 and 10,240 MB, as the draft already proposes.
- On Lambda the PoC should pin `AI_WORKER_TORCH_THREADS` to the allotted vCPUs (1 at 1,769 MB, 2 at about 3,538 MB and so on). It should not rely on the CPU count, to avoid the oversubscription penalty shown in GDEV-AI.

### Gaps
- The official PyTorch note "CPU threading and TorchScript inference" (intra-op/inter-op pools, defaults) returned HTTP 404 at both docs.pytorch.org URLs tried, so its guidance is not cited here.
- No published ResNet-50 benchmark measured on AWS Lambda itself was found.

## 8. Is Lambda→Lambda synchronous invocation an AWS-documented anti-pattern?

### Takeaway
Yes. The Lambda Developer Guide itself (not only the Compute Blog) lists "Lambda functions calling Lambda functions" as an anti-pattern. It names cost, error handling, tight coupling and concurrency as the problems, and recommends SQS between functions or Step Functions. Since late 2025 it explicitly exempts durable functions.

### Cited Findings
- "While Lambda functions directly calling other Lambda functions is generally an anti-pattern due to cost and complexity concerns, this doesn't apply to durable functions." — [Event-driven architectures: anti-patterns](https://docs.aws.amazon.com/lambda/latest/dg/concepts-event-driven-architectures.html#functions-calling-functions)
- Listed problems — [Event-driven architectures](https://docs.aws.amazon.com/lambda/latest/dg/concepts-event-driven-architectures.html):
  - **Cost**: callers are billed while waiting.
  - **Error handling** becomes complex in nested calls.
  - **Tight coupling**: "the availability of the entire workflow is limited by the slowest function".
  - **Scaling**: "The concurrency of all three functions must be equal".
- Remedies: "use an Amazon SQS queue between Lambda functions" or "use AWS Step Functions". — [Event-driven architectures](https://docs.aws.amazon.com/lambda/latest/dg/concepts-event-driven-architectures.html)
- The same page also lists "The Lambda monolith" and "Synchronous waiting within a single Lambda function" as anti-patterns. — [Event-driven architectures](https://docs.aws.amazon.com/lambda/latest/dg/concepts-event-driven-architectures.html)
- The draft cites [AWS Compute Blog: Operating Lambda anti-patterns, part 3](https://aws.amazon.com/blogs/compute/operating-lambda-anti-patterns-in-event-driven-architectures-part-3). Its body did not render here, but the developer-guide page above carries the same content and is the stronger, current citation.

### Inferences
- The draft's design (`gateway-fn` → SQS `dedup-semantic` → `ai-worker-fn`) follows the documented remedy, while a synchronous proxy Lambda would be the documented anti-pattern. The draft's reasoning is verified.
- The draft also cites [Lambda + Step Functions](https://docs.aws.amazon.com/lambda/latest/dg/with-step-functions.html) for the claim that Lambda "may not be suitable" for compute-intensive workloads. That claim was **not re-verified** in this pass.

### Gaps
- None material beyond the unverified compute-intensive wording.

## 9. Overall verdict and local validation without deploying

### Takeaway
For a bursty, low-volume, CPU-only, ~100 MB-weight model, Lambda with a container image is the best-supported choice in eu-central-1:
- It scales to zero with no idle cost.
- It allows up to 10 GB of memory, a 10 GB image and a 30-minute timeout.
- SnapStart for Python container images is GA in Frankfurt.
- The SQS event source mapping avoids the documented Lambda→Lambda anti-pattern.

The alternatives either cost money when idle (Fargate ≈ 33–41 USD/month, LMI with 3 instances, provisioned concurrency ≈ 40 USD/month per 3 GB environment) or add a hop with no compute gain (SageMaker Serverless). The handler can be validated locally with the Runtime Interface Emulator. SnapStart, ESM batching and real cold-start numbers cannot be validated without deploying.

### Cited Findings
- AWS frames default Lambda as best for "bursty traffic that can handle some cold-start time, or applications without sustained load that benefit from scale to zero", and LMI as best for "high volume predictable traffic". — [LMI docs](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances.html)
- The Runtime Interface Emulator is "a proxy for Lambda's Runtime and Extensions APIs", and "The AWS base images for Lambda include the runtime interface emulator". To test locally, run `docker run -p 9000:8080 <image>`, then `curl -XPOST "http://localhost:9000/2015-03-31/functions/function/invocations" -d '{}'`. Limitations: it does not emulate Lambda orchestration, network or security configuration, or X-Ray and other integrations. It is Linux-only, on x86-64 and arm64. `AWS_LAMBDA_FUNCTION_TIMEOUT` and `AWS_LAMBDA_FUNCTION_MEMORY_SIZE` can be set. — [aws-lambda-runtime-interface-emulator (GitHub)](https://github.com/aws/aws-lambda-runtime-interface-emulator)
- Lambda Web Functions (2026) cap environments at 2 vCPU and 2 GB, with a 10 s init timeout and a 30 s default request timeout. They are HTTP-server oriented, so they are a poor fit for an SQS-driven model worker. — [Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html)

### Inferences
- What can be validated locally:
  - The handler logic, including an SQS-shaped event JSON with `Records[]` and a `batchItemFailures` response.
  - Model loading from the image.
  - Approximate `Init`/`Duration` on a CPU-limited container (`docker run --cpus=1 --memory=1769m`), with `AI_WORKER_TORCH_THREADS=1`.
- What cannot be validated locally:
  - SnapStart snapshot/restore and the 10 s restore limit.
  - Real Lambda CPU share.
  - ESM batching, partial-batch-response retries and DLQ behaviour.
  - Image lazy-loading effects.
  - Billing.
- The thesis should label hosting numbers as "estimated from Price List eu-central-1 rates and assumed duration". It should not present them as measured.

### Gaps
- Whether the RIE emulates SnapStart lifecycle endpoints (`/runtime/restore/next`) is not documented in the RIE README. Assume it does not.
- AWS SAM CLI `sam local invoke` and its interplay with SnapStart were not researched.
