package dedup

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"testing"

	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/grpcclient"
)

func TestMain(m *testing.M) {
	slog.SetDefault(slog.New(slog.NewTextHandler(io.Discard, nil)))
	os.Exit(m.Run())
}

// fakeDeduper records the last ProcessImage call and returns a fixed verdict.
type fakeDeduper struct {
	result    grpcclient.DedupResult
	err       error
	calls     int
	key       string
	size      int64
	threshold float32
	body      []byte
}

func (f *fakeDeduper) ProcessImage(_ context.Context, key string, size int64, threshold float32, body io.Reader) (grpcclient.DedupResult, error) {
	f.calls++
	f.key = key
	f.size = size
	f.threshold = threshold
	f.body, _ = io.ReadAll(body)
	return f.result, f.err
}

// imageFile writes data to a temporary file and returns a record for it.
func imageFile(t *testing.T, name string, data []byte) *domain.ImageRecord {
	t.Helper()
	path := filepath.Join(t.TempDir(), name)
	if err := os.WriteFile(path, data, 0o600); err != nil {
		t.Fatal(err)
	}
	return &domain.ImageRecord{ID: name, FilePath: path, FileName: name, SizeBytes: int64(len(data))}
}

func sha256Hex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

func stageNames(img *domain.ImageRecord) []string {
	names := make([]string, len(img.Stages))
	for i, s := range img.Stages {
		names[i] = s.Name
	}
	return names
}

func stageDecisions(img *domain.ImageRecord) []string {
	decisions := make([]string, len(img.Stages))
	for i, s := range img.Stages {
		decisions[i] = s.Decision
	}
	return decisions
}
