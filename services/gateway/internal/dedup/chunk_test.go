package dedup

import (
	"bytes"
	"context"
	"math/rand"
	"testing"

	"github.com/restic/chunker"

	"s3-dedup-engine/services/gateway/internal/storage/storagetest"
)

func randomBytes(n int, seed int64) []byte {
	data := make([]byte, n)
	rand.New(rand.NewSource(seed)).Read(data)
	return data
}

func firstChunk(t *testing.T, data []byte) []byte {
	t.Helper()
	c, err := readFirstChunk(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	return c
}

// Below the CDC minimum (512 KiB) the first chunk is the whole file, so the
// chunk hash equals the full SHA-256 (thesis 3.3, c = h).
func TestChunkHashEqualsFullHashBelowMinSize(t *testing.T) {
	data := randomBytes(300<<10, 1)
	img := imageFile(t, "small.jpg", data)

	if _, err := NewChunkPipeline(storagetest.NewDynamo()).Process(context.Background(), img); err != nil {
		t.Fatal(err)
	}
	if img.ChunkHash != sha256Hex(data) {
		t.Fatalf("chunk hash %s != full hash %s", img.ChunkHash, sha256Hex(data))
	}
}

func TestChunkBoundaryWithinMinMaxForLargeFile(t *testing.T) {
	data := randomBytes(3<<20, 2)
	n := len(firstChunk(t, data))
	if n < chunker.MinSize || n > chunker.MaxSize || n >= len(data) {
		t.Fatalf("first chunk = %d bytes, want a CDC cut in [%d, %d] below %d",
			n, chunker.MinSize, chunker.MaxSize, len(data))
	}
}

// Content-defined chunking: bytes after the first cut do not move it.
func TestChunkHashStableUnderChangesAfterFirstChunk(t *testing.T) {
	data := randomBytes(3<<20, 3)
	first := firstChunk(t, data)

	appended := append(append([]byte(nil), data...), randomBytes(100<<10, 4)...)
	edited := append([]byte(nil), data...)
	edited[len(first)+1000] ^= 0xFF
	for name, variant := range map[string][]byte{"appended": appended, "edited tail": edited} {
		if got := firstChunk(t, variant); !bytes.Equal(got, first) {
			t.Fatalf("%s: first chunk changed (%d -> %d bytes)", name, len(first), len(got))
		}
	}
}

func TestChunkEmptyFileReturnsError(t *testing.T) {
	img := imageFile(t, "empty.jpg", nil)
	if _, err := NewChunkPipeline(storagetest.NewDynamo()).Process(context.Background(), img); err == nil {
		t.Fatal("empty file accepted")
	}
}

func TestChunkSetsChunkMatchedFromQuery(t *testing.T) {
	data := []byte("some image bytes")
	for _, seeded := range []bool{false, true} {
		dynamo := storagetest.NewDynamo()
		if seeded {
			dynamo.SeedChunk(sha256Hex(data), "any-full", storagetest.ChunkRecord{})
		}
		img := imageFile(t, "a.jpg", data)
		decision, err := NewChunkPipeline(dynamo).Process(context.Background(), img)
		if err != nil {
			t.Fatal(err)
		}
		if decision != DecisionContinue || img.ChunkMatched != seeded {
			t.Fatalf("seeded=%v: decision = %v, chunk_matched = %v", seeded, decision, img.ChunkMatched)
		}
		if n := dynamo.CallCount("QueryChunkCandidates"); n != 1 {
			t.Fatalf("QueryChunkCandidates called %d times", n)
		}
	}
}
