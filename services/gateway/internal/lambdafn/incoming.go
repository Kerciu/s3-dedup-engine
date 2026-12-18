package lambdafn

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"os"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/sqs"

	"s3-dedup-engine/services/gateway/internal/dedup"
	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/ingest"
	"s3-dedup-engine/services/gateway/internal/storage"
)

// processIncoming is the binary stage for one dedup-incoming message. A
// message may carry several records; it fails as a whole if any record
// fails, and the idempotency claims make the retry skip finished records.
func (h *Handler) processIncoming(ctx context.Context, body string) error {
	objects, err := ParseS3Notification(body)
	if err != nil {
		return err
	}
	for _, ev := range objects {
		if err := h.processObject(ctx, ev); err != nil {
			return fmt.Errorf("%s: %w", ev.Key, err)
		}
	}
	return nil
}

// processObject claims the S3 event, runs the hash stages on a local copy of
// the object and either finishes a bit-identical duplicate or hands the image
// to the semantic stage.
func (h *Handler) processObject(ctx context.Context, ev ObjectEvent) error {
	if ev.Bucket != h.cfg.Bucket {
		return fmt.Errorf("event for bucket %q, function serves %q", ev.Bucket, h.cfg.Bucket)
	}
	eventKey := ev.IdempotencyKey()
	claim, err := h.idempotency.Claim(ctx, eventKey, h.now(), h.cfg.Lease)
	if err != nil {
		return fmt.Errorf("claim event: %w", err)
	}
	switch claim {
	case storage.ClaimDone:
		slog.Info("skipping processed s3 event", "idempotency_key", eventKey)
		return nil
	case storage.ClaimInProgress:
		return fmt.Errorf("event %s is in progress elsewhere", eventKey)
	}

	if err := h.processClaimed(ctx, ev, eventKey); err != nil {
		// Drop the claim so the SQS redelivery can retry at once instead of
		// waiting out the lease. The lease still covers a crash, where no
		// Release runs.
		if relErr := h.idempotency.Release(ctx, eventKey); relErr != nil {
			slog.Error("release event claim", "idempotency_key", eventKey, "error", relErr)
		}
		return err
	}
	return nil
}

// processClaimed does the work of an event this invocation has claimed.
func (h *Handler) processClaimed(ctx context.Context, ev ObjectEvent, eventKey string) error {
	local, err := os.CreateTemp(h.cfg.TempDir, "incoming-*")
	if err != nil {
		return fmt.Errorf("create temp file: %w", err)
	}
	localPath := local.Name()
	_ = local.Close()
	defer os.Remove(localPath)

	if _, err := h.incoming.Download(ctx, ev.Key, localPath); err != nil {
		if errors.Is(err, storage.ErrIncomingMissing) {
			return h.finishMissing(ctx, ev.Key, eventKey)
		}
		return fmt.Errorf("download incoming object: %w", err)
	}

	img, err := ingest.LoadImageRecord(localPath)
	if err != nil {
		return err
	}
	// LoadImageRecord names the record after the temp file; the payload,
	// metadata and FILE# keys use the uploaded name.
	img.ID = ev.FileName
	img.FileName = ev.FileName

	decision, err := h.binaryChain.Execute(ctx, img)
	if err != nil {
		return fmt.Errorf("execute dedup chain: %w", err)
	}
	if decision == dedup.DecisionSoftDedup {
		slog.Info("bit-identical duplicate", "file", img.FileName, "existing_s3_key", img.ExistingS3Key)
		if err := h.writeMetadata(ctx, img); err != nil {
			return err
		}
		return h.finish(ctx, ev.Key, eventKey)
	}

	if err := fillHashes(img, localPath); err != nil {
		return err
	}
	return h.sendSemantic(ctx, newSemanticRequest(ev, img, h.cfg.Threshold))
}

// fillHashes adds the FullHash the chain skipped when no chunk candidate
// matched, so the final stage can index the image without the bytes.
func fillHashes(img *domain.ImageRecord, localPath string) error {
	f, err := os.Open(localPath)
	if err != nil {
		return fmt.Errorf("open image for hashing: %w", err)
	}
	defer f.Close()
	return ingest.FillHashes(img, f)
}

func (h *Handler) sendSemantic(ctx context.Context, req SemanticRequest) error {
	body, err := json.Marshal(req)
	if err != nil {
		return fmt.Errorf("marshal semantic request: %w", err)
	}
	if _, err := h.sqs.SendMessage(ctx, &sqs.SendMessageInput{
		QueueUrl:    aws.String(h.cfg.SemanticQueueURL),
		MessageBody: aws.String(string(body)),
	}); err != nil {
		return fmt.Errorf("send semantic request: %w", err)
	}
	slog.Info("sent image to semantic stage", "file", req.FileName, "idempotency_key", req.IdempotencyKey)
	return nil
}
