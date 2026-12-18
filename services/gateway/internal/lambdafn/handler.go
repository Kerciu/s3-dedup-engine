package lambdafn

import (
	"context"
	"fmt"
	"log/slog"
	"os"
	"strconv"
	"time"

	"github.com/aws/aws-lambda-go/events"
	"github.com/aws/aws-sdk-go-v2/service/sqs"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/dedup"
	"s3-dedup-engine/services/gateway/internal/storage"
)

// SQSSender is the part of *sqs.Client the binary stage uses.
type SQSSender interface {
	SendMessage(ctx context.Context, params *sqs.SendMessageInput, optFns ...func(*sqs.Options)) (*sqs.SendMessageOutput, error)
}

// Config is the function environment.
type Config struct {
	Bucket           string
	Table            string
	SemanticQueueURL string
	IncomingQueueARN string
	ResultsQueueARN  string
	Threshold        float64
	Lease            time.Duration
	// TempDir holds the downloaded object while the hash stages read it;
	// os.TempDir() (/tmp on Lambda) when empty.
	TempDir string
}

// LoadConfig reads the environment through getenv (os.Getenv in main).
func LoadConfig(getenv func(string) string) (Config, error) {
	cfg := Config{
		Bucket:           getenv(constants.EnvDedupBucket),
		Table:            getenv(constants.EnvMetadataTable),
		SemanticQueueURL: getenv(constants.EnvSemanticQueueURL),
		IncomingQueueARN: getenv(constants.EnvIncomingQueueARN),
		ResultsQueueARN:  getenv(constants.EnvResultsQueueARN),
		Threshold:        constants.DefaultCosineThreshold,
		Lease:            constants.DefaultIdempotencyLease,
	}
	required := []struct{ name, value string }{
		{constants.EnvDedupBucket, cfg.Bucket},
		{constants.EnvMetadataTable, cfg.Table},
		{constants.EnvSemanticQueueURL, cfg.SemanticQueueURL},
		{constants.EnvIncomingQueueARN, cfg.IncomingQueueARN},
		{constants.EnvResultsQueueARN, cfg.ResultsQueueARN},
	}
	for _, r := range required {
		if r.value == "" {
			return Config{}, fmt.Errorf("%s is not set", r.name)
		}
	}
	if raw := getenv(constants.EnvDedupThreshold); raw != "" {
		v, err := strconv.ParseFloat(raw, 64)
		if err != nil || v <= 0 || v > 2 {
			return Config{}, fmt.Errorf("%s=%q: want a cosine distance in (0, 2]", constants.EnvDedupThreshold, raw)
		}
		cfg.Threshold = v
	}
	if raw := getenv(constants.EnvIdempotencyLeaseSeconds); raw != "" {
		v, err := strconv.Atoi(raw)
		if err != nil || v <= 0 {
			return Config{}, fmt.Errorf("%s=%q: want a positive number of seconds", constants.EnvIdempotencyLeaseSeconds, raw)
		}
		cfg.Lease = time.Duration(v) * time.Second
	}
	return cfg, nil
}

// Handler is gateway-fn. It routes each SQS record by the queue it came from.
type Handler struct {
	cfg         Config
	clients     *storage.Clients
	incoming    storage.IncomingClient
	idempotency storage.IdempotencyClient
	sqs         SQSSender
	binaryChain *dedup.DedupChain
	now         func() time.Time
}

// NewHandler wires the adapters. The binary stage runs only the two hash
// stages of the CLI chain; the semantic stage is another function.
func NewHandler(cfg Config, adapters *storage.LambdaAdapters, sender SQSSender) *Handler {
	if cfg.TempDir == "" {
		cfg.TempDir = os.TempDir()
	}
	return &Handler{
		cfg:         cfg,
		clients:     adapters.Clients,
		incoming:    adapters.Incoming,
		idempotency: adapters.Idempotency,
		sqs:         sender,
		binaryChain: dedup.NewDedupChain(
			dedup.NewChunkPipeline(adapters.Clients.Dynamo),
			dedup.NewFullHashPipeline(adapters.Clients.Dynamo),
		),
		now: time.Now,
	}
}

// Handle processes a batch with ReportBatchItemFailures: a failed record is
// reported by its MessageId and returns to its queue; the others are deleted.
// It never returns an error, which would fail the whole batch.
func (h *Handler) Handle(ctx context.Context, event events.SQSEvent) (events.SQSEventResponse, error) {
	resp := events.SQSEventResponse{BatchItemFailures: []events.SQSBatchItemFailure{}}
	for _, msg := range event.Records {
		if err := h.processMessage(ctx, msg); err != nil {
			slog.Error("record failed",
				"message_id", msg.MessageId,
				"queue", msg.EventSourceARN,
				"error", err,
			)
			resp.BatchItemFailures = append(resp.BatchItemFailures, events.SQSBatchItemFailure{ItemIdentifier: msg.MessageId})
		}
	}
	return resp, nil
}

func (h *Handler) processMessage(ctx context.Context, msg events.SQSMessage) error {
	switch msg.EventSourceARN {
	case h.cfg.IncomingQueueARN:
		return h.processIncoming(ctx, msg.Body)
	case h.cfg.ResultsQueueARN:
		return h.processResult(ctx, msg.Body)
	default:
		return fmt.Errorf("message from unexpected queue %q", msg.EventSourceARN)
	}
}
