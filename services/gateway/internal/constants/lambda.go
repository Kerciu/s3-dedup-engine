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
