package dedup

import (
	"context"
	"errors"
	"path/filepath"
	"testing"

	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/storage/storagetest"
)

func TestFullHashSkippedWithoutChunkMatch(t *testing.T) {
	dynamo := storagetest.NewDynamo()
	// The file does not exist: a skipped stage must not even open it.
	img := &domain.ImageRecord{FileName: "a.jpg", FilePath: filepath.Join(t.TempDir(), "missing.jpg")}

	decision, err := NewFullHashPipeline(dynamo).Process(context.Background(), img)
	if err != nil {
		t.Fatal(err)
	}
	if decision != DecisionContinue || img.FullHash != "" || img.SoftDedup {
		t.Fatalf("decision = %v, full_hash = %q, soft_dedup = %v", decision, img.FullHash, img.SoftDedup)
	}
	if len(dynamo.Calls()) != 0 {
		t.Fatalf("dynamo calls = %v, want none", dynamo.Calls())
	}
}

func TestFullHashHitReturnsSoftDedup(t *testing.T) {
	data := []byte("bit-identical copy")
	dynamo := storagetest.NewDynamo()
	dynamo.SeedChunk("c1", sha256Hex(data), storagetest.ChunkRecord{S3Key: "payloads/kept.jpg", FileName: "kept.jpg"})
	img := imageFile(t, "copy.jpg", data)
	img.ChunkHash, img.ChunkMatched = "c1", true

	decision, err := NewFullHashPipeline(dynamo).Process(context.Background(), img)
	if err != nil {
		t.Fatal(err)
	}
	if decision != DecisionSoftDedup || !img.SoftDedup {
		t.Fatalf("decision = %v, soft_dedup = %v", decision, img.SoftDedup)
	}
	if img.FullHash != sha256Hex(data) {
		t.Fatalf("full_hash = %q", img.FullHash)
	}
	// Analytics tell hash_duplicate from semantic_duplicate by an empty
	// ExistingImageKey, so the hash stage must leave it unset (K3 adds a
	// separate field for the kept object).
	if img.ExistingImageKey != "" {
		t.Fatalf("existing_image_key = %q, want empty", img.ExistingImageKey)
	}
	if img.ExistingS3Key != "payloads/kept.jpg" {
		t.Fatalf("existing_s3_key = %q, want payloads/kept.jpg", img.ExistingS3Key)
	}
}

func TestFullHashMissContinuesAndKeepsHash(t *testing.T) {
	data := []byte("same first chunk, different file")
	dynamo := storagetest.NewDynamo()
	dynamo.SeedChunk("c1", "another-full-hash", storagetest.ChunkRecord{S3Key: "payloads/other.jpg"})
	img := imageFile(t, "new.jpg", data)
	img.ChunkHash, img.ChunkMatched = "c1", true

	decision, err := NewFullHashPipeline(dynamo).Process(context.Background(), img)
	if err != nil {
		t.Fatal(err)
	}
	if decision != DecisionContinue || img.SoftDedup {
		t.Fatalf("decision = %v, soft_dedup = %v", decision, img.SoftDedup)
	}
	// The hash is kept so that uploadImage indexes the file without rehashing.
	if img.FullHash != sha256Hex(data) {
		t.Fatalf("full_hash = %q", img.FullHash)
	}
}

func TestFullHashLookupErrorIsReturned(t *testing.T) {
	boom := errors.New("throttled")
	dynamo := storagetest.NewDynamo()
	dynamo.Fail["GetByChunkAndFull"] = boom
	img := imageFile(t, "a.jpg", []byte("x"))
	img.ChunkHash, img.ChunkMatched = "c1", true

	if _, err := NewFullHashPipeline(dynamo).Process(context.Background(), img); !errors.Is(err, boom) {
		t.Fatalf("err = %v, want wrapped %v", err, boom)
	}
}
