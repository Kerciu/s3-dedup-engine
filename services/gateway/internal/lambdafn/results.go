package lambdafn

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/dedup"
	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/ingest"
	"s3-dedup-engine/services/gateway/internal/storage"
)

// processResult is the final stage for one dedup-results message. It writes
// what processImage in the CLI writes after the verdict, in the same order,
// with the incoming object copied to payloads/ instead of uploaded. The
// writes are repeatable, so a redelivered result is safe.
func (h *Handler) processResult(ctx context.Context, body string) error {
	var res SemanticResult
	if err := json.Unmarshal([]byte(body), &res); err != nil {
		return fmt.Errorf("decode semantic result: %w", err)
	}
	if err := res.validate(); err != nil {
		return err
	}
	if res.Bucket != h.cfg.Bucket {
		return fmt.Errorf("result for bucket %q, function serves %q", res.Bucket, h.cfg.Bucket)
	}

	img := res.imageRecord()
	img.QualityScore = res.QualityScore
	img.SemanticDistance = res.Distance
	img.ExistingImageKey = res.ExistingImageKey
	decision, err := dedup.ApplySemanticStatus(img, res.Status)
	if err != nil {
		return err
	}
	slog.Info("semantic dedup verdict",
		"file", img.FileName,
		"status", res.Status,
		"decision", decision.String(),
		"quality_score", res.QualityScore,
		"distance", res.Distance,
		"existing_image_key", res.ExistingImageKey,
	)
	if img.ReplaceExisting {
		if img.ExistingImageKey == "" {
			return fmt.Errorf("replaced status missing existing_image_key")
		}
		h.measureReplaced(ctx, img)
	}

	if err := h.writeMetadata(ctx, img); err != nil {
		return err
	}
	if decision == dedup.DecisionAcceptFull {
		if err := h.incoming.CopyToPayload(ctx, res.Key, img.FileName); err != nil {
			if errors.Is(err, storage.ErrIncomingMissing) {
				return h.finishMissing(ctx, res.Key, res.IdempotencyKey)
			}
			return fmt.Errorf("copy payload: %w", err)
		}
		s3Key := constants.S3PayloadKeyPrefix + img.FileName
		if err := ingest.IndexImage(ctx, h.clients, img, s3Key); err != nil {
			return err
		}
		slog.Info("stored image", "s3_key", s3Key, "replace_existing", img.ReplaceExisting)
		if err := ingest.RetireReplaced(ctx, h.clients, img); err != nil {
			return err
		}
	}
	return h.finish(ctx, res.Key, res.IdempotencyKey)
}

// measureReplaced sets DeletedBytes as SimilarityPipeline does: the size of
// the incumbent payload, or only the size decrease when the new image takes
// over the same key. A failed HEAD only loses the number.
func (h *Handler) measureReplaced(ctx context.Context, img *domain.ImageRecord) {
	size, err := h.clients.S3.PayloadBytes(ctx, img.ExistingImageKey)
	if err != nil {
		slog.Debug("could not stat replaced s3 object", "key", img.ExistingImageKey, "error", err)
		return
	}
	if img.ExistingImageKey == img.FileName {
		if size > img.SizeBytes {
			img.DeletedBytes = size - img.SizeBytes
		}
		return
	}
	img.DeletedBytes = size
}

// writeMetadata stores metadata/<id>.json, written for every outcome.
func (h *Handler) writeMetadata(ctx context.Context, img *domain.ImageRecord) error {
	meta, err := json.Marshal(img)
	if err != nil {
		return fmt.Errorf("marshal metadata: %w", err)
	}
	if err := h.clients.S3.UploadMetadata(ctx, img.ID+".json", meta); err != nil {
		return fmt.Errorf("upload metadata: %w", err)
	}
	return nil
}

// finish removes the incoming object and marks the S3 event DONE. The
// object goes first: a retry after a failed Complete finds it missing and
// completes through finishMissing.
func (h *Handler) finish(ctx context.Context, incomingKey, eventKey string) error {
	if err := h.incoming.Delete(ctx, incomingKey); err != nil {
		return fmt.Errorf("delete incoming object: %w", err)
	}
	return h.complete(ctx, eventKey)
}

// finishMissing ends an event whose incoming object is gone (an earlier
// delivery finished it, or it expired). Retrying cannot bring it back.
func (h *Handler) finishMissing(ctx context.Context, incomingKey, eventKey string) error {
	slog.Warn("incoming object missing; completing event without retry",
		"key", incomingKey,
		"idempotency_key", eventKey,
	)
	return h.complete(ctx, eventKey)
}

func (h *Handler) complete(ctx context.Context, eventKey string) error {
	if err := h.idempotency.Complete(ctx, eventKey); err != nil {
		return fmt.Errorf("complete event: %w", err)
	}
	return nil
}
