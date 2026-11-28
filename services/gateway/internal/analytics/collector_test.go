package analytics

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"s3-dedup-engine/services/gateway/internal/domain"
)

func TestRecordClassification(t *testing.T) {
	collector := NewCollector()
	collector.Record(&domain.ImageRecord{SizeBytes: 100}, nil)
	collector.Record(&domain.ImageRecord{SizeBytes: 50, SoftDedup: true}, nil)
	collector.Record(&domain.ImageRecord{SizeBytes: 40, SoftDedup: true, ExistingImageKey: "kept.jpg"}, nil)
	collector.Record(&domain.ImageRecord{SizeBytes: 80, ReplaceExisting: true, DeletedBytes: 70}, nil)
	collector.Record(&domain.ImageRecord{SizeBytes: 10}, fmt.Errorf("unreadable"))

	snap := collector.Snapshot()
	if snap.TotalProcessedCount != 5 || snap.TotalProcessedBytes != 280 {
		t.Fatalf("total = %d images / %d bytes", snap.TotalProcessedCount, snap.TotalProcessedBytes)
	}
	if snap.UploadedUniqueCount != 1 || snap.UploadedUniqueBytes != 100 {
		t.Fatalf("unique = %d / %d", snap.UploadedUniqueCount, snap.UploadedUniqueBytes)
	}
	if snap.HashChunkDuplicateCount != 1 || snap.HashChunkSavedBytes != 50 {
		t.Fatalf("hash = %d / %d", snap.HashChunkDuplicateCount, snap.HashChunkSavedBytes)
	}
	if snap.SemanticDuplicateCount != 1 || snap.SemanticSavedBytes != 40 {
		t.Fatalf("semantic = %d / %d", snap.SemanticDuplicateCount, snap.SemanticSavedBytes)
	}
	if snap.ReplacedCount != 1 || snap.ReplacedDeletedBytes != 70 {
		t.Fatalf("replaced = %d / %d", snap.ReplacedCount, snap.ReplacedDeletedBytes)
	}
	if snap.FailedCount != 1 || snap.FailedBytes != 10 {
		t.Fatalf("failed = %d / %d", snap.FailedCount, snap.FailedBytes)
	}
	if snap.BytesNotUploaded != 90 || snap.BytesRemovedFromBucket != 70 || snap.TotalStorageSavedBytes != 160 {
		t.Fatalf("saved split = not uploaded %d removed %d total %d", snap.BytesNotUploaded, snap.BytesRemovedFromBucket, snap.TotalStorageSavedBytes)
	}
	if snap.BytesNotUploadedPercent > 100 {
		t.Fatalf("not-uploaded percent = %v", snap.BytesNotUploadedPercent)
	}
	parts := snap.UploadedUniqueCount + snap.HashChunkDuplicateCount + snap.SemanticDuplicateCount + snap.ReplacedCount + snap.FailedCount
	if parts != snap.TotalProcessedCount {
		t.Fatalf("counts do not add up: %d != %d", parts, snap.TotalProcessedCount)
	}
}

func TestRecordConcurrent(t *testing.T) {
	collector := NewCollector()
	var wg sync.WaitGroup
	for i := 0; i < 100; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			collector.Record(&domain.ImageRecord{SizeBytes: 1, SoftDedup: true}, nil)
		}()
	}
	wg.Wait()
	snap := collector.Snapshot()
	if snap.TotalProcessedCount != 100 || snap.HashChunkDuplicateCount != 100 || snap.HashChunkSavedBytes != 100 {
		t.Fatalf("concurrent snapshot = %+v", snap)
	}
}

func TestReplacementRemovalDoesNotInflateUploadPercent(t *testing.T) {
	collector := NewCollector()
	collector.Record(&domain.ImageRecord{SizeBytes: 100, ReplaceExisting: true, DeletedBytes: 10_000_000}, nil)
	snap := collector.Snapshot()
	if snap.BytesNotUploaded != 0 || snap.BytesNotUploadedPercent != 0 {
		t.Fatalf("not uploaded = %d / %v%%", snap.BytesNotUploaded, snap.BytesNotUploadedPercent)
	}
	if snap.BytesRemovedFromBucket != 10_000_000 || snap.TotalStorageSavedBytes != 10_000_000 {
		t.Fatalf("removed = %d total %d", snap.BytesRemovedFromBucket, snap.TotalStorageSavedBytes)
	}
}

func TestEventWriterAppendsImageAndSummary(t *testing.T) {
	dir := t.TempDir()
	collector, err := NewCollectorWithEvents(dir)
	if err != nil {
		t.Fatal(err)
	}
	defer collector.Close()
	collector.Record(&domain.ImageRecord{
		FileName:         "Q00003.jpg",
		SizeBytes:        12,
		SoftDedup:        true,
		ExistingImageKey: "R326040.jpg",
		SemanticDistance: 0.4,
	}, nil)
	events, err := os.ReadFile(filepath.Join(dir, "events.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(events), `"file":"Q00003.jpg"`) || !strings.Contains(string(events), `"outcome":"semantic_duplicate"`) {
		t.Fatalf("events = %s", events)
	}
	summary, err := os.ReadFile(filepath.Join(dir, "summary.json"))
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(summary), `"semantic_duplicate_count": 1`) {
		t.Fatalf("summary = %s", summary)
	}
}

// K3: a bit-identical copy names the kept object in its event, and it is
// still counted as hash_duplicate (classification uses existing_image_key).
func TestHashDuplicateEventCarriesKeptObjectKey(t *testing.T) {
	dir := t.TempDir()
	collector, err := NewCollectorWithEvents(dir)
	if err != nil {
		t.Fatal(err)
	}
	defer collector.Close()
	collector.Record(&domain.ImageRecord{
		FileName:      "R1_dup.jpg",
		SizeBytes:     12,
		SoftDedup:     true,
		ExistingS3Key: "payloads/R1.jpg",
	}, nil)
	events, err := os.ReadFile(filepath.Join(dir, "events.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{`"outcome":"hash_duplicate"`, `"existing_s3_key":"payloads/R1.jpg"`} {
		if !strings.Contains(string(events), want) {
			t.Fatalf("events = %s, missing %s", events, want)
		}
	}
	if strings.Contains(string(events), `"existing_image_key"`) {
		t.Fatalf("hash duplicate event has existing_image_key: %s", events)
	}
}
