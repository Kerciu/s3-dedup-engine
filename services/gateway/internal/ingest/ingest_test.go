package ingest

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"hash/crc32"
	"image"
	"image/png"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/storage"
	"s3-dedup-engine/services/gateway/internal/storage/storagetest"
)

func TestMain(m *testing.M) {
	slog.SetDefault(slog.New(slog.NewTextHandler(io.Discard, nil)))
	os.Exit(m.Run())
}

func fakeClients() (*storage.Clients, *storagetest.Dynamo, *storagetest.S3) {
	d, s := storagetest.NewDynamo(), storagetest.NewS3()
	return &storage.Clients{Dynamo: d, S3: s}, d, s
}

func sha256Hex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

func TestFillHashesComputesMissingHashesAndRewinds(t *testing.T) {
	body := []byte("not really an image, just bytes")
	r := bytes.NewReader(body)
	img := &domain.ImageRecord{FileName: "a.png"}

	if err := FillHashes(img, r); err != nil {
		t.Fatal(err)
	}
	if want := sha256Hex(body); img.FullHash != want || img.ChunkHash != want {
		t.Fatalf("full = %q, chunk = %q, want %q (file shorter than one chunk)", img.FullHash, img.ChunkHash, want)
	}
	if pos, _ := r.Seek(0, io.SeekCurrent); pos != 0 {
		t.Fatalf("reader left at %d, want 0", pos)
	}
}

func TestFillHashesKeepsExistingHashes(t *testing.T) {
	r := bytes.NewReader([]byte("body"))
	img := &domain.ImageRecord{FileName: "a.png", FullHash: "h1", ChunkHash: "c1"}

	if err := FillHashes(img, r); err != nil {
		t.Fatal(err)
	}
	if img.FullHash != "h1" || img.ChunkHash != "c1" {
		t.Fatalf("hashes overwritten: %+v", img)
	}
}

func TestIndexImageWritesFileAndChunkRecords(t *testing.T) {
	clients, dynamo, _ := fakeClients()
	img := &domain.ImageRecord{FileName: "a.png", Width: 8, Height: 6, SizeBytes: 99, ChunkHash: "c1", FullHash: "h1"}

	if err := IndexImage(context.Background(), clients, img, "payloads/a.png"); err != nil {
		t.Fatal(err)
	}
	file, ok := dynamo.File("a.png")
	if !ok || file.S3Key != "payloads/a.png" || file.ChunkHash != "c1" || file.FullHash != "h1" || file.SizeBytes != 99 {
		t.Fatalf("FILE# record = %+v, found = %v", file, ok)
	}
	if rec, ok := dynamo.Chunk("c1", "h1"); !ok || rec.S3Key != "payloads/a.png" || rec.FileName != "a.png" {
		t.Fatalf("CHUNK# record = %+v, found = %v", rec, ok)
	}
	if n := dynamo.CallCount("DeleteChunkFull"); n != 0 {
		t.Fatalf("DeleteChunkFull called %d times on a first write", n)
	}
}

// K2: a later run overwrites a.png with other content. The CHUNK# record of
// the old content must go, or a later copy of the old content would be
// reported as a duplicate of the object that now holds the new content.
func TestIndexImageOverwrittenNameDeletesStaleChunkRecord(t *testing.T) {
	clients, dynamo, _ := fakeClients()
	dynamo.SeedFile("a.png", storage.FileMeta{S3Key: "payloads/a.png", ChunkHash: "c-old", FullHash: "h-old"})
	dynamo.SeedChunk("c-old", "h-old", storagetest.ChunkRecord{S3Key: "payloads/a.png", FileName: "a.png"})
	img := &domain.ImageRecord{FileName: "a.png", ChunkHash: "c-new", FullHash: "h-new"}

	if err := IndexImage(context.Background(), clients, img, "payloads/a.png"); err != nil {
		t.Fatal(err)
	}
	if _, ok := dynamo.Chunk("c-old", "h-old"); ok {
		t.Fatal("stale CHUNK# record of the overwritten content is still there")
	}
	if _, ok := dynamo.Chunk("c-new", "h-new"); !ok {
		t.Fatal("CHUNK# record of the new content missing")
	}
	if file, _ := dynamo.File("a.png"); file.ChunkHash != "c-new" || file.FullHash != "h-new" {
		t.Fatalf("FILE# record not updated: %+v", file)
	}
}

func TestIndexImageOverwriteWithSameContentKeepsChunkRecord(t *testing.T) {
	clients, dynamo, _ := fakeClients()
	dynamo.SeedFile("a.png", storage.FileMeta{S3Key: "payloads/a.png", ChunkHash: "c1", FullHash: "h1"})
	img := &domain.ImageRecord{FileName: "a.png", ChunkHash: "c1", FullHash: "h1"}

	if err := IndexImage(context.Background(), clients, img, "payloads/a.png"); err != nil {
		t.Fatal(err)
	}
	if n := dynamo.CallCount("DeleteChunkFull"); n != 0 {
		t.Fatalf("DeleteChunkFull called %d times for unchanged content", n)
	}
	if _, ok := dynamo.Chunk("c1", "h1"); !ok {
		t.Fatal("CHUNK# record missing")
	}
}

func TestRetireReplacedSkipsSameKey(t *testing.T) {
	clients, dynamo, s3 := fakeClients()
	img := &domain.ImageRecord{FileName: "a.png", ReplaceExisting: true, ExistingImageKey: "a.png"}

	if err := RetireReplaced(context.Background(), clients, img); err != nil {
		t.Fatal(err)
	}
	if len(dynamo.Calls())+len(s3.Calls()) != 0 {
		t.Fatalf("calls: dynamo %v, s3 %v", dynamo.Calls(), s3.Calls())
	}
}

func TestRetireReplacedDeletesPayloadMetadataFileAndChunkRecords(t *testing.T) {
	clients, dynamo, s3 := fakeClients()
	s3.SeedPayload("old.png", []byte("old"))
	s3.SeedMetadata("old.png.json", []byte("{}"))
	dynamo.SeedFile("old.png", storage.FileMeta{S3Key: "payloads/old.png", ChunkHash: "c-old", FullHash: "h-old"})
	dynamo.SeedChunk("c-old", "h-old", storagetest.ChunkRecord{S3Key: "payloads/old.png", FileName: "old.png"})
	dynamo.SeedChunk("c-new", "h-new", storagetest.ChunkRecord{S3Key: "payloads/new.png", FileName: "new.png"})
	img := &domain.ImageRecord{FileName: "new.png", ReplaceExisting: true, ExistingImageKey: "old.png"}

	if err := RetireReplaced(context.Background(), clients, img); err != nil {
		t.Fatal(err)
	}
	if _, ok := s3.Payload("old.png"); ok {
		t.Fatal("incumbent payload not deleted")
	}
	if _, ok := s3.Metadata("old.png.json"); ok {
		t.Fatal("incumbent metadata not deleted")
	}
	if _, ok := dynamo.File("old.png"); ok {
		t.Fatal("incumbent FILE# record not deleted")
	}
	if _, ok := dynamo.Chunk("c-old", "h-old"); ok {
		t.Fatal("incumbent CHUNK# record not deleted")
	}
	if _, ok := dynamo.Chunk("c-new", "h-new"); !ok {
		t.Fatal("the new file's CHUNK# record was deleted")
	}
}

// Documents a known gap: without the incumbent's FILE# record its hashes are
// unknown, so its CHUNK# record cannot be found and stays.
func TestRetireReplacedWithoutFileRecordKeepsChunkIndex(t *testing.T) {
	clients, dynamo, s3 := fakeClients()
	s3.SeedPayload("old.png", []byte("old"))
	dynamo.SeedChunk("c-old", "h-old", storagetest.ChunkRecord{S3Key: "payloads/old.png", FileName: "old.png"})
	img := &domain.ImageRecord{FileName: "new.png", ReplaceExisting: true, ExistingImageKey: "old.png"}

	if err := RetireReplaced(context.Background(), clients, img); err != nil {
		t.Fatal(err)
	}
	if _, ok := s3.Payload("old.png"); ok {
		t.Fatal("incumbent payload not deleted")
	}
	if n := dynamo.CallCount("DeleteChunkFull"); n != 0 {
		t.Fatalf("DeleteChunkFull called %d times without a FILE# record", n)
	}
	if _, ok := dynamo.Chunk("c-old", "h-old"); !ok {
		t.Fatal("expected the CHUNK# record to remain")
	}
}

// pngWithHeaderSize returns a valid 1x1 PNG whose IHDR claims width x height;
// image.DecodeConfig reads only the header, so no large buffer is needed.
func pngWithHeaderSize(t *testing.T, width, height uint32) []byte {
	t.Helper()
	var buf bytes.Buffer
	if err := png.Encode(&buf, image.NewGray(image.Rect(0, 0, 1, 1))); err != nil {
		t.Fatal(err)
	}
	data := buf.Bytes()
	// signature (8) | length (4) | "IHDR" (4) | width (4) | height (4) | ... | CRC
	binary.BigEndian.PutUint32(data[16:20], width)
	binary.BigEndian.PutUint32(data[20:24], height)
	binary.BigEndian.PutUint32(data[29:33], crc32.ChecksumIEEE(data[12:29]))
	return data
}

// K8: a header above the pixel limit fails before any stage runs.
func TestLoadImageRecordRejectsOversizedHeader(t *testing.T) {
	dir := t.TempDir()
	big := filepath.Join(dir, "bomb.png")
	if err := os.WriteFile(big, pngWithHeaderSize(t, 10000, 6000), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := LoadImageRecord(big); err == nil || !strings.Contains(err.Error(), "limit") {
		t.Fatalf("err = %v, want pixel-limit error", err)
	}
	ok := filepath.Join(dir, "ok.png")
	if err := os.WriteFile(ok, pngWithHeaderSize(t, 5000, 5000), 0o600); err != nil {
		t.Fatal(err)
	}
	img, err := LoadImageRecord(ok)
	if err != nil || img.Width != 5000 || img.Height != 5000 {
		t.Fatalf("25 Mpx header: img = %+v, err = %v", img, err)
	}
}
