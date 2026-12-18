package dedup

import "s3-dedup-engine/services/gateway/internal/domain"

// ApplySemanticStatus maps an AI worker status (inserted, replaced,
// duplicate_rejected) onto img and returns the upload decision, exactly as
// SimilarityPipeline does. The Lambda gateway uses it when the verdict arrives
// on a queue instead of over gRPC.
func ApplySemanticStatus(img *domain.ImageRecord, status string) (DedupDecision, error) {
	return applySemanticStatus(img, status)
}
