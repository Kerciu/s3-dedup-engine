// Package lambdafn is gateway-fn, the AWS Lambda variant of the dedup gateway.
// One function consumes two SQS queues: dedup-incoming (S3 notifications for
// incoming/, the binary stage) and dedup-results (verdicts of the semantic
// stage, the final writes).
package lambdafn

import (
	"fmt"
	"path"
	"strings"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/domain"
)

// SemanticRequest is the dedup-semantic message the binary stage sends when
// neither hash stage settled the image. The JSON names are shared with the
// Python semantic function.
type SemanticRequest struct {
	Bucket         string  `json:"bucket"`
	Key            string  `json:"key"`
	FileName       string  `json:"file_name"`
	Sequencer      string  `json:"sequencer"`
	IdempotencyKey string  `json:"idempotency_key"`
	SizeBytes      int64   `json:"size_bytes"`
	Width          int     `json:"width"`
	Height         int     `json:"height"`
	ChunkHash      string  `json:"chunk_hash"`
	FullHash       string  `json:"full_hash"`
	Threshold      float64 `json:"threshold"`
}

// SemanticResult is the dedup-results message: the request it answers, with
// its fields at the top level of the JSON object, plus the verdict.
type SemanticResult struct {
	SemanticRequest
	Status           string  `json:"status"`
	Distance         float32 `json:"distance"`
	QualityScore     float32 `json:"quality_score"`
	ExistingImageKey string  `json:"existing_image_key"`
}

// newSemanticRequest builds the message for img, read from the object of ev.
func newSemanticRequest(ev ObjectEvent, img *domain.ImageRecord, threshold float64) SemanticRequest {
	return SemanticRequest{
		Bucket:         ev.Bucket,
		Key:            ev.Key,
		FileName:       ev.FileName,
		Sequencer:      ev.Sequencer,
		IdempotencyKey: ev.IdempotencyKey(),
		SizeBytes:      img.SizeBytes,
		Width:          img.Width,
		Height:         img.Height,
		ChunkHash:      img.ChunkHash,
		FullHash:       img.FullHash,
		Threshold:      threshold,
	}
}

// validate rejects a message that cannot name the incoming object, its
// payload name or its idempotency record. The key must lie under incoming/,
// so a malformed message can never copy or delete a stored payload.
func (r SemanticRequest) validate() error {
	switch {
	case r.Key == "":
		return fmt.Errorf("message has no key")
	case !strings.HasPrefix(r.Key, constants.S3IncomingKeyPrefix):
		return fmt.Errorf("message key %q is outside %s", r.Key, constants.S3IncomingKeyPrefix)
	case r.IdempotencyKey == "":
		return fmt.Errorf("message for %s has no idempotency_key", r.Key)
	case r.FileName == "" || r.FileName != path.Base(r.Key):
		return fmt.Errorf("message file_name %q does not match key %q", r.FileName, r.Key)
	}
	return nil
}

// imageRecord rebuilds the record the final writes start from. The binary
// stage already computed every field the index needs.
func (r SemanticRequest) imageRecord() *domain.ImageRecord {
	return &domain.ImageRecord{
		ID:        r.FileName,
		FileName:  r.FileName,
		Width:     r.Width,
		Height:    r.Height,
		SizeBytes: r.SizeBytes,
		ChunkHash: r.ChunkHash,
		FullHash:  r.FullHash,
	}
}
