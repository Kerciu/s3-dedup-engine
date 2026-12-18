# Vector index and decision serialization on AWS (eu-central-1) for the soft-dedup PoC

Scope: whether Aurora PostgreSQL Serverless v2 (min 0 ACU) + pgvector, reached from a Lambda outside a VPC through the RDS Data API, is the best fit for the atomic "nearest neighbour, then insert/replace/reject" decision (512-d L2-normalised SSCD, cosine distance, threshold 0.60, `pg_advisory_xact_lock(74821001)` + `SELECT ... FOR UPDATE`), compared with RDS Proxy, S3 Vectors, SQS FIFO and DynamoDB locks. All pages fetched on 2026-12-18. The draft report "Architektura deduplikacji obrazów w AWS.md" was checked claim by claim; status is marked VERIFIED / REFUTED / CORRECTED / NEW / UNVERIFIED.

## 1. Aurora Serverless v2 scaling to 0 ACU (auto-pause)

### Takeaway
Auto-pause is documented and works with the Data API. Supported versions, the 300 s default and the ~15 s / 30 s+ resume times in the draft are all correct. The draft missed one thing that matters for the code: a Data API call to a paused cluster can fail fast with `DatabaseResumingException` (HTTP 400, "wait a few seconds and try again"). The Lambda therefore needs an explicit retry loop with backoff of about 30+ s in total. It cannot rely on one long call.

### Cited Findings
- VERIFIED: For Aurora PostgreSQL the engine "must be running at least version 16.3, 15.7, 14.12, or 13.15" to use auto-pause (min capacity 0 ACU). — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- VERIFIED: `SecondsUntilAutoPause` has a minimum of 300 s, "That's the default if you don't specify an interval", and a maximum of 86,400 s (one day). It is set through `--serverless-v2-scaling-configuration MinCapacity=0,...,SecondsUntilAutoPause=N`, and the property disappears when min capacity is set to a nonzero value. — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- VERIFIED: "the typical time to resume might be approximately 15 seconds, we recommend that you adjust any client timeout settings to be longer than 15 seconds". If an instance "remains paused more than 24 hours, Aurora can put the instance into a deeper sleep… the resume time can be 30 seconds or longer, roughly equivalent to doing a reboot". — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- VERIFIED: "If you send a request to your cluster through the RDS Data API, Aurora resumes the writer instance if it's paused. Then Aurora processes the Data API request." — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- NEW: The Data API reference lists `DatabaseResumingException` for `BeginTransaction` and `ExecuteStatement`: "A request was cancelled because the Aurora Serverless DB instance was paused. The Data API request automatically resumes the DB instance. Wait a few seconds and try again." (HTTP 400). `DatabaseUnavailableException` (HTTP 504) means "The writer instance in the DB cluster isn't available." — [ExecuteStatement API](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_ExecuteStatement.html), [BeginTransaction API](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_BeginTransaction.html)
- VERIFIED: Retry guidance: "We recommend implementing retry logic for connections to Aurora clusters that have some Aurora serverless instances with auto-pause enabled. For example, you might retry any failed connection three times." Also: "retry the connection if the first attempt return an error that has a transient cause… An error that happens immediately after resuming might be a timeout, or some error related to database limits." — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- VERIFIED: Pause is blocked by "any user-initiated connections… regardless of whether the connections aren't running any SQL statements". An associated RDS Proxy "maintains an open connection to each DB instance… Thus, any Aurora serverless instances in such a cluster won't automatically pause". Logical replication, global database primary/secondary, zero-ETL and any provisioned instance in the cluster also prevent pause. "For incompatible features, you won't get any error." — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- NEW: After an administrative wake-up (maintenance, upgrade, parameter-group change), "Aurora waits at least 20 minutes before pausing that instance again". A resumed instance "begins with a relatively small capacity and scales up from there". Autovacuum running at pause time is cancelled, and `pg_cron` jobs are skipped while paused. — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- NEW: While paused the instance status still shows "available", and only `CPUUtilization`/`ACUUtilization` (0 %) and `ServerlessDatabaseCapacity` (0) are emitted. Pause/resume events are `RDS-EVENT-0370`–`0374`. — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- VERIFIED: Instance charge is zero while paused, and "AWS still charges for Aurora storage and other aspects of the cluster". — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- VERIFIED (pgvector): the latest minors ship pgvector 0.8.2: 18.6/18.4, 17.11/17.10, 16.15/16.14. 0.8.1 is in 18.3, 17.9 and 16.13. 0.8.0 is in 17.4–17.7 and 16.8–16.11. 16.6 and below ship 0.7.x or 0.5.1. — [Aurora PostgreSQL extension versions](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)

### Inferences
- Combined version floor for this design: auto-pause (≥16.3), Data API (≥16.1 in Frankfurt) and pgvector 0.8.x (≥16.8) all hold on 16.8+, 17.4+ or 18.3+. Picking the newest minor (16.15 / 17.11 / 18.6) gives pgvector 0.8.2, which matches the draft's choice.
- The two documented behaviours (Data API "resumes then processes" vs. `DatabaseResumingException` "request was cancelled… try again") are not contradictory if the Data API waits briefly and then gives up. The code must handle both. A Lambda retry loop on `DatabaseResumingException`/`DatabaseUnavailableException`/`StatementTimeoutException` with exponential backoff and ≥35–45 s total budget (covering the >24 h deep-sleep case) is needed. The `ai-worker-fn` timeout of about 60 s in the draft is tight once SDK timeouts (≥60 s recommended, see §2) are added.
- The PoC's SQS-driven Lambda would wake the cluster on every burst. Cost savings depend on gaps longer than 300 s plus the 20-minute post-maintenance hold.

### Gaps
- No AWS document states how long the Data API waits internally before returning `DatabaseResumingException`, or whether the first call ever succeeds directly after a pause. This can only be measured with a deployment (pause >300 s, then call; pause >24 h, then call).
- No eu-central-1 ACU-hour price was fetched in this session. The draft's figures are us-east-1.

## 2. RDS Data API with Aurora PostgreSQL (Serverless v2 / provisioned)

### Takeaway
The Data API is available in Frankfurt for all relevant Aurora PostgreSQL versions. Transactions (`BeginTransaction` → `ExecuteStatement(transactionId)` → `CommitTransaction`) are documented with a 3-minute idle timeout and a **1-hour** maximum lifetime (the 24 h value is superseded). No AWS document explicitly says a Data API transaction keeps one backend connection. It follows from PostgreSQL semantics and from the pooling doc, so `pg_advisory_xact_lock` should hold until commit, but a deployed test is still needed. Session-scoped advisory locks (`pg_advisory_lock`) would be unsafe, because connections are reused after `DISCARD ALL`.

### Cited Findings
- VERIFIED: Frankfurt (eu-central-1) supports the Data API for "Aurora PostgreSQL provisioned and Aurora serverless" from 18.3, 17.4, 16.1, 15.3, 14.8 and 13.11 upward. Only China and Israel (Tel Aviv) show "Not available". — [Data API regions/versions](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Concepts.Aurora_Fea_Regions_DB-eng.Feature.Data_API.html)
- VERIFIED: The Data API "doesn't require a persistent connection", uses credentials stored in Secrets Manager, and "enables you to access your DB cluster without your needing to configure a Lambda function to access resources in a virtual private cloud (VPC)". — [Using the RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)
- CORRECTED (transaction lifetime): "A transaction can run for a maximum of 1 hour. A transaction is terminated and rolled back automatically after 1 hour. A transaction times out if no calls use its transaction ID in three minutes… it's rolled back automatically." The 24 h figure in the task brief is superseded by the current API reference. — [BeginTransaction API](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_BeginTransaction.html)
- VERIFIED: "Make sure that each transactional call runs within three minutes of the previous one." An expired or aborted transaction surfaces as "Transaction <id> isn't found". — [Data API troubleshooting](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.troubleshooting.html)
- NEW: Statement timeout: "By default, the Data API cancels an operation and returns a timeout error if the operation doesn't finish processing within 45 seconds". `continueAfterTimeout` lets it continue. AWS recommends SDK/HTTP timeouts of "at least one minute", because an SDK-side timeout plus automatic retry "might insert duplicate data". — [Data API timeouts](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-timeouts.html)
- NEW: Sending a second request on a transaction ID while one is running returns `DatabaseErrorException: Transaction is still running a query` immediately. Multi-statement SQL in one call is not supported. — [Data API troubleshooting](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.troubleshooting.html)
- VERIFIED: Limitations: writer instance only, no T instance classes, `scram-sha-256` only for PG ≥14, and "The response size limit is 1 MiB". — [Data API limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html)
- NEW: `sql` length limit 65,536 characters. "Array parameters are not supported". Calls without `transactionId` autocommit. The JSON-formatted result (`formatRecordsAs=JSON`) has a 10 MB limit. — [ExecuteStatement API](https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_ExecuteStatement.html)
- NEW: Unsupported result types raise `UnsupportedResultException`. The documented workaround is to "cast the unsupported data type to `TEXT`" (e.g. `SELECT custom_type::TEXT`). — [Data API troubleshooting](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.troubleshooting.html)
- NEW (session semantics): "RDS Data API maintains a pool of database connections and reuses them across calls… on PostgreSQL, RDS Data API runs the `DISCARD ALL` statement to clear session state such as temporary tables, prepared statements, and session-level parameters". Extension-owned state may survive the reset, so "Create and release that state within the same transaction". — [Data API session management](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.session-management.html)
- UNVERIFIED (draft claim "transaction pins one connection so `pg_advisory_xact_lock` holds"): no AWS page found states this explicitly. The session-management page describes reuse between calls only. — [Data API session management](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.session-management.html)
- UNVERIFIED (pgvector via Data API): no AWS document covers passing a `vector` parameter. The draft's approach (send the embedding as a string parameter `'[0.1,…]'` and cast `:emb::vector`, return distances/IDs only, cast any `vector` output `::text`) matches the documented TEXT-cast workaround above but is itself an inference.
- VERIFIED (pricing, us-east-1 only): the draft quotes $0.35 per million Data API requests up to 32 KB. The Frankfurt rate was not fetched in this session. — [Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/) (from draft, not re-fetched)

### Inferences
- A PostgreSQL transaction cannot span backend connections, so a Data API `transactionId` must map to one backend for its lifetime. Under that assumption `pg_advisory_xact_lock(74821001)` and `SELECT … FOR UPDATE` taken in the first `ExecuteStatement` hold until `CommitTransaction`/`RollbackTransaction`, or until the 3-min idle or 1-h limit rolls back. This is a strong inference, not a documented guarantee.
- If the Lambda dies mid-transaction, the lock is held for up to 3 minutes (idle timeout) before automatic rollback. During that window every other decision blocks behind the global lock. Each blocked `ExecuteStatement` call hits the 45 s statement timeout. This failure mode does not exist with a direct libpq connection, where a TCP drop ends the backend quickly. It should be documented and covered by retries.
- Session-level advisory locks (`pg_advisory_lock`) must not be used: `DISCARD ALL` would release them (PostgreSQL's `DISCARD ALL` includes `pg_advisory_unlock_all()`, per the [PostgreSQL DISCARD docs](https://www.postgresql.org/docs/current/sql-discard.html), not re-fetched in this session) at the end of the call, so they would not span calls. The reference code already uses the transaction-scoped variant.
- `hnsw.ef_search` must be set with `SET LOCAL` inside the transaction, never session-wide.
- The 512-d vector as a text literal (~5–6 KB) is far below the 65,536-char `sql` limit and the 1 MiB response limit.
- Each decision costs about 4–6 HTTPS round trips (Begin, lock, NN query, insert/update, Commit). Global-lock throughput is then 1 / T_critical_section, which cannot be measured without a deployment.

### Gaps
- No AWS statement confirms that a Data API transaction keeps one backend connection or that advisory xact locks survive across calls. Validation needs a deployed cluster: two concurrent Data API transactions call `pg_advisory_xact_lock(74821001)` while a third session watches `pg_locks`.
- The Frankfurt Data API price was not re-verified.
- The `SqlParameter.typeHint` list was not fetched this session. Whether a `typeHint` could help with `vector` is unknown; a plain string plus SQL cast is the safe assumption.

## 3. RDS Proxy

### Takeaway
The draft's pinning analysis is correct: transaction-scoped advisory locks do not pin. RDS Proxy is a poor fit for a scale-to-zero PoC, though. It must live in the DB's VPC (so the Lambda must join the VPC and needs endpoints or NAT for S3/SQS/DynamoDB), it holds connections that stop Aurora from ever auto-pausing, and it bills per ACU-hour consumed by the database. The "minimum 8 ACU" charge could not be confirmed on the official pricing page.

### Cited Findings
- VERIFIED: "RDS Proxy does not pin on transaction level advisory locks, specifically `pg_advisory_xact_lock`, `pg_advisory_xact_lock_shared`, `pg_try_advisory_xact_lock`, and `pg_try_advisory_xact_lock_shared`." Session-level `pg_advisory_lock`/`pg_try_advisory_lock` do pin. — [RDS Proxy pinning](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)
- VERIFIED: PostgreSQL pin triggers also include `SET` (except "`SET LOCAL` inside an explicit transaction block"), with the note "This exemption does not apply to `set_config(name, value, true)`". `PREPARE`/`DISCARD`/`DEALLOCATE`/`EXECUTE`, temp tables, cursors, `LISTEN`, loading libraries, and "Manipulating sequences using functions such as `nextval` and `setval`" also pin. — [RDS Proxy pinning](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)
- NEW: "Any statement with a text size greater than 16 KB causes the proxy to pin the session." — [RDS Proxy pinning](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html), [RDS Proxy for Aurora](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.html)
- NEW: "RDS Proxy doesn't support session pinning filters for PostgreSQL." — [RDS Proxy for Aurora](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.html)
- VERIFIED: "Your RDS Proxy must be in the same virtual private cloud (VPC) as the database. The proxy can't be publicly accessible". Cross-VPC endpoints exist. "You can use RDS Proxy with Aurora serverless clusters, but not with Aurora Serverless v1 clusters." — [RDS Proxy for Aurora](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.html)
- VERIFIED: An associated RDS Proxy keeps Aurora Serverless instances from auto-pausing. — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- PARTLY VERIFIED (pricing): the official page says RDS Proxy is "priced per vCPU per hour" for provisioned instances and "per Aurora Capacity Unit (ACU) per hour consumed by your database" for Aurora Serverless, with "a 10-minute minimum charge following a billable status change". The page as fetched showed **no** "minimum 8 ACU" statement and no Frankfurt rate. The draft's 8-ACU minimum still rests on a secondary source ([DEV.to](https://dev.to/aws-builders/caught-in-a-cost-optimization-trap-aurora-serverless-v2-with-rds-proxy-2mng)). — [RDS Proxy pricing](https://aws.amazon.com/rds/proxy/pricing/)

### Inferences
- The reference SQL (xact lock, `FOR UPDATE`, ~5–6 KB statements) would multiplex fine through the proxy if the driver (psycopg 3) does not use server-side prepared statements. psycopg 3 auto-prepares after `prepare_threshold` (default 5) executions, so `prepare_threshold=None` would be needed (psycopg behaviour, not verified here). The statement must also stay under 16 KB, and the identity/serial column default must not count as "manipulating sequences" (unclear).
- With min 0 ACU the proxy brings no benefit, because it disables the pause. Its fixed cost plus VPC endpoints (or NAT) dominates a PoC's bill. It is only reasonable for a sustained-traffic production variant where Lambda runs in a VPC anyway.

### Gaps
- No official AWS statement for a minimum ACU charge for RDS Proxy on Serverless v2, and no Frankfurt rate. Price List API (`AmazonRDS`, `EUC1-` usage types) would settle it without deploying.
- Whether an implicit `nextval` from a `GENERATED … AS IDENTITY`/`serial` default triggers pinning is not documented. It is measurable only on a deployed proxy (`DatabaseConnectionsCurrentlySessionPinned`).

## 4. Amazon S3 Vectors

### Takeaway
S3 Vectors is available in eu-central-1, its writes are strongly consistent, its limits fit easily, and its idle cost is about zero. Two facts weaken it as a replacement for the decision store. First, the API reference describes query results as **approximate nearest neighbours**. Second, AWS does not document the formula for the returned `cosine` distance, so the 0.60 threshold cannot be assumed to transfer. There are no transactions or conditional writes, so check-then-insert needs an external serializer.

### Cited Findings
- VERIFIED: Europe (Frankfurt) `eu-central-1`, endpoint `s3vectors.eu-central-1.api.aws` (dual-stack). PrivateLink interface endpoints are supported. — [S3 Vectors regions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-regions-quotas.html)
- UNVERIFIED in this session: GA date 2 Dec 2025 (draft cites [What's New](https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-s3-vectors-generally-available), not re-fetched). The current user guide presents it as a regular, non-preview service. — [S3 Vectors overview](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors.html)
- VERIFIED: "Writes to S3 Vectors are strongly consistent, which means that you can immediately access the most recently added data." — [S3 Vectors overview](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors.html)
- VERIFIED: latency "sub-second latency for infrequent queries and as low as 100 milliseconds for more frequent queries". AWS also calls it "ideal for workloads where queries are less frequent". "Image deduplication – Detect and remove duplicate or near-duplicate images" is a listed use case. — [S3 Vectors overview](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors.html)
- NEW: The `QueryVectors` permission description says it retrieves "vector keys of **approximate nearest neighbors** and computed distances". Responses include `distanceMetric` (`euclidean | cosine`) and per-result `distance` when `returnDistance=true`. — [QueryVectors API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_S3VectorBuckets_QueryVectors.html)
- CONFIRMED GAP: metric options are "**Cosine** – Measures the cosine of the angle between vectors. Best for normalized vectors…" and Euclidean. No formula for the returned distance (e.g. 1 − cos) is given. Metric and dimension are immutable after index creation. — [Vector indexes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-indexes.html). A third-party library (LangChain4j) converts S3 Vectors cosine distance with `(1 − distance + 1)/2`, which implies distance = 1 − cos, but this is not an AWS statement. — [LangChain4j S3 Vectors](https://docs.langchain4j.dev/integrations/embedding-stores/amazon-s3-vectors)
- VERIFIED and extended (limits): dimension 1–4,096. Up to 2 billion vectors per index. 10,000 indexes per bucket and 10,000 buckets per Region. "Combined PutVectors and DeleteVectors requests per second per vector index: Up to 1,000". "Combined vectors inserted and deleted per second per vector index: Up to 2,500". Up to 500 vectors per PutVectors/DeleteVectors call, 100 per GetVectors call. Top-K up to 10,000 per query, 100 results per page. Payload up to 20 MiB. Metadata up to 100 KB (`ENHANCED`) / 40 KB (`CLASSIC`), filterable up to 40 KB / 2 KB. — [S3 Vectors limitations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-limitations.html)
- NEW: Index modes `ENHANCED` and `CLASSIC`. "A vector bucket created on or after September 30, 2026 has a default index mode of `ENHANCED`". Full-text (BM25) and hybrid (RRF) search are also available now. — [Vector indexes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-indexes.html), [QueryVectors API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_S3VectorBuckets_QueryVectors.html)
- VERIFIED: The API surface is Put/Get/List/Query/DeleteVectors. No conditional-write or transaction parameter appears in the QueryVectors/overview pages. — [S3 Vectors overview](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors.html), [QueryVectors API](https://docs.aws.amazon.com/AmazonS3/latest/API/API_S3VectorBuckets_QueryVectors.html)
- VERIFIED (pricing, US East examples): PUT $0.20/GB, with "PUT is subject to a minimum charge of 128KB per PUT". Storage $0.06/GB-month. Queries "$2.50/MM queries" plus data processed $0.004/TB (first 100K vectors), $0.002/TB (100K–10M) and $0.0004/TB (10M+). Data returned $0.01/GB (first 512 KB per query free). Logical size: "Each dimension in a vector equals 4 bytes", keys "1 byte… per character", plus metadata. No Frankfurt rate shown. — [S3 pricing](https://aws.amazon.com/s3/pricing/)
- VERIFIED (draft): the AWS Database Blog (May 2026) recommends pgvector where strong consistency/ACID is needed and S3 Vectors where eventual consistency is acceptable. — [AWS Database Blog](https://aws.amazon.com/blogs/database/query-billion-scale-vectors-with-sql-integrating-amazon-s3-vectors-and-aurora-postgresql/) (cited by draft, not re-fetched)

### Inferences
- One 512-d float32 vector is ~2 KB logical. A single-vector PUT is billed at 128 KB: 128 KB × $0.20/GB ≈ $0.0000244 (with 1 GB = 2^30 B), about $0.0000256 with 1 GB = 10^9 B. This matches the draft's order of magnitude. Batching is impossible when each decision must insert immediately.
- Because the search is approximate, a true neighbour at distance < 0.60 can occasionally be missed, which produces a false `inserted`. pgvector HNSW is also approximate, so the reference implementation has the same property in principle. The recall of the two engines differs and is not documented for S3 Vectors.
- Strong consistency only makes a write visible to queries that start after it completes. Two concurrent decisions on near-duplicates can both miss each other, so a serializer (§5) is still mandatory.

### Gaps
- The returned `cosine` distance formula is not documented. It can be checked offline only for the formula; real behaviour needs a deployed index, e.g. insert two known unit vectors and compare with `<=>`.
- No recall/accuracy figure for S3 Vectors ANN was found.
- The Frankfurt S3 Vectors rates were not shown on the pricing page.

## 5. Alternative serialization: SQS FIFO, DynamoDB lock

### Takeaway
A single FIFO message group gives global serialization with no lock code: Lambda never runs two invocations for one group. It serializes the whole stage (embedding included), though, and a failing message blocks the group. A DynamoDB conditional-write lease replicates `pg_advisory_xact_lock` but needs fencing that S3 Vectors cannot check. Neither is needed when Aurora is the store: the advisory lock already serializes only the critical section. They only matter if the store lacks transactions (S3 Vectors, OpenSearch).

### Cited Findings
- VERIFIED: "At any point in time, only one Lambda instance will be processing messages from a specific message group ID". "If a message from group ID 'A' is being processed and another message from group ID 'A' arrives, the second message will not trigger a new Lambda instance until the first message is fully processed." — [SQS FIFO + Lambda](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/fifo-queue-lambda-behavior.html)
- VERIFIED: FIFO throughput (non-high-throughput mode): "Each partition in a FIFO queue is limited to 300 transactions per second, per API action", or 3,000 messages/s with batches of 10. In high-throughput mode Europe (Frankfurt) allows up to 19,000 TPS non-batched and 190,000 messages/s batched. Messages "within a single group are processed sequentially". — [SQS message quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html)
- VERIFIED (draft): S3 event notifications cannot target FIFO queues directly ([S3 destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html), cited by draft, not re-fetched). In the proposed design `gateway-fn` sends to `dedup-semantic` itself, so FIFO is possible there.
- VERIFIED (draft): DynamoDB locking guidance warns about clock skew and holders blocking until lease expiry. — [DynamoDB distributed locking](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/BestPractices_DistributedLocking.html) (cited by draft, not re-fetched)

### Inferences
- With one group the SQS API limits (300 TPS) are irrelevant. The ceiling is 1 / (embedding time + decision time) per second, e.g. about 2 images/s at 0.5 s. Under Aurora + advisory lock, embeddings run in parallel and only the ~4–6 Data API calls are serialized.
- A DynamoDB lease plus S3 Vectors moves atomicity into application code. A crash between `PutVectors` and the decision record leaves an orphan vector, so idempotent replay (GetVectors by key first) is required.
- None of these removes the need for serialization. Each only changes where it happens. With Aurora the advisory lock remains the simplest correct option.

### Gaps
- Behaviour of a FIFO group under a poison message with DLQ/maxReceiveCount was not re-fetched this session. The draft's claim about Lambda SQS FIFO batch error handling is unverified here.

## 6. Other candidate vector stores (one line each)

### Takeaway
For a PoC needing ACID plus scale-to-zero, Aurora Serverless v2 (0 ACU) is the only managed PostgreSQL option that idles at storage-only cost. RDS for PostgreSQL and Aurora provisioned have a fixed instance cost. OpenSearch Serverless can now reach 0 OCU in collection groups (superseding the older 2-OCU minimum), but it has no transactions.

### Cited Findings
- NEW / SUPERSEDES older knowledge: OpenSearch Serverless: "If the minimum is set to 0, no OCUs are needed when idle". "The minimum OCU capacity for a collection group is 0 OCUs for indexing and 0 OCUs for search". The docs advise using a minimum "to avoid cold start delays when scaling from zero". Classic collections without a group use account-level settings. The older 2-OCU (1-OCU without redundancy) minimum applies to those older setups. — [OpenSearch Serverless capacity](https://docs.aws.amazon.com/opensearch-service/latest/developerguide/serverless-scaling.html)
- Aurora provisioned instances "won't automatically pause". A cluster containing any provisioned instance also keeps its Serverless writer awake. — [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)
- The Data API is Aurora-only ("web-services interface to an Amazon Aurora DB cluster"). RDS for PostgreSQL + pgvector would therefore need a Lambda in a VPC with a direct or proxied connection. — [Data API regions](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Concepts.Aurora_Fea_Regions_DB-eng.Feature.Data_API.html)
- S3 Vectors exports snapshots to OpenSearch Serverless for high-QPS search. — [S3 Vectors overview](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors.html)

### Inferences
- RDS for PostgreSQL + pgvector: a smallest always-on instance means a fixed monthly cost, plus VPC networking (NAT or endpoints) for the Lambda. Not attractive for an idle PoC.
- Aurora provisioned: always-on instance cost and no Data API benefit over Serverless v2. Only relevant at steady high load.
- OpenSearch Serverless vector: idle cost can now be ~0, but it gives cold starts and no transactions (same serialization problem as S3 Vectors). Its exact distance scoring for cosine also differs from pgvector (not checked here).

### Gaps
- Exact eu-central-1 prices for OCU-hours, RDS instance hours and Aurora ACU-hours were not fetched. Use `finops.py` / the Price List API.
- Whether OpenSearch Serverless 0-OCU applies to vector search collection groups in eu-central-1 specifically was not checked.

## Overall verdict and what can be validated without deploying

### Takeaway
For this PoC, Aurora PostgreSQL Serverless v2 (min 0 ACU, ≥16.8 / 17.4 / 18.3, ideally 16.15/17.11/18.6 with pgvector 0.8.2) through the Data API remains the best choice. It is the only option that keeps the existing SQL, HNSW/`<=>` semantics, the 0.60 threshold and ACID atomicity unchanged, with no Lambda VPC and near-zero idle compute cost. Its costs: a resume delay of 15–30+ s handled by retries on `DatabaseResumingException`, a 3-min/1-h transaction envelope, and one undocumented assumption (the Data API transaction keeps a single backend, so the xact advisory lock holds across calls). S3 Vectors becomes preferable only if ACID is given up and an external serializer is added, and only after the cosine distance formula is checked empirically.

### Cited Findings
- The supporting facts are cited in sections 1–6 above.

### Inferences
- Can be validated without deploying: version/extension compatibility (docs). SQL correctness of the Data API-shaped transaction against local pgvector: emulate Begin/Execute/Commit as separate statements on one connection with `SET LOCAL`, and avoid session state. Retry/backoff logic with mocked `DatabaseResumingException`/`StatementTimeoutException`/`TransactionNotFoundException` (botocore Stubber). Cost models from the Price List API. The race argument (why consistency alone is insufficient) by reasoning or a local two-thread test.
- Needs a deployment: actual resume latency and Data API error sequence after >300 s and >24 h pauses. Whether `pg_advisory_xact_lock` blocks a second Data API transaction (observe `pg_locks`). Per-call Data API latency (T_critical_section). The S3 Vectors cosine distance formula and recall versus `<=>`. RDS Proxy pinning metrics. FIFO poison-message behaviour.

### Gaps
- No primary source anywhere states the Data API's transaction-to-connection mapping. This remains the single critical unverified assumption of the recommended design.
