package constants

import "time"

// Constants used only by the AWS Lambda variant of the gateway
// (cmd/gateway-lambda): the incoming prefix and the idempotency record.
const (
	S3IncomingKeyPrefix = "incoming/"

	PrefixEvent       = "EVENT#"
	DynamoSKEvent     = "EVENT"
	DynamoStatusAttr  = "Status"
	DynamoLeaseAttr   = "LeaseUntil"
	DynamoExpiresAttr = "ExpiresAt"
	StatusInProgress  = "IN_PROGRESS"
	StatusDone        = "DONE"
	IdempotencyTTL    = 14 * 24 * time.Hour
	// IdempotencyMaxClaimAttempts bounds the claim/read loop when the record
	// changes between the conditional put and the read.
	IdempotencyMaxClaimAttempts = 3
)

// Environment and S3 event constants of gateway-fn (cmd/gateway-lambda).
// DEDUP_BUCKET and METADATA_TABLE are EnvDedupBucket and EnvMetadataTable
// from const.go.
const (
	EnvSemanticQueueURL        = "SEMANTIC_QUEUE_URL"
	EnvIncomingQueueARN        = "INCOMING_QUEUE_ARN"
	EnvResultsQueueARN         = "RESULTS_QUEUE_ARN"
	EnvDedupThreshold          = "DEDUP_THRESHOLD"
	EnvIdempotencyLeaseSeconds = "IDEMPOTENCY_LEASE_SECONDS"
	// DefaultIdempotencyLease is how long the binary stage holds an event
	// before another delivery of the same S3 event may take it over. A failed
	// attempt releases its claim; the lease only covers a crashed invocation.
	DefaultIdempotencyLease = 300 * time.Second
	// S3TestEventName marks the message S3 sends once when a notification
	// configuration is saved; it has no Records array.
	S3TestEventName = "s3:TestEvent"
	// S3ObjectCreatedPrefix starts the eventName of every s3:ObjectCreated:*
	// record (Put, Post, Copy, CompleteMultipartUpload).
	S3ObjectCreatedPrefix = "ObjectCreated:"
)
