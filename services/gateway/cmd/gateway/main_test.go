package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"errors"
	"hash/crc32"
	"image"
	"image/png"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"s3-dedup-engine/services/gateway/internal/dedup"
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

// writePNG writes a small PNG whose pixels depend on shade, so different
// shades give different bytes.
func writePNG(t *testing.T, dir, name string, shade uint8) string {
	t.Helper()
	img := image.NewGray(image.Rect(0, 0, 8, 6))
	for i := range img.Pix {
		img.Pix[i] = shade + uint8(i)
	}
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, name)
	if err := os.WriteFile(path, buf.Bytes(), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}

// verdict is a single-stage chain standing in for the dedup stages.
type verdict struct {
	decision  dedup.DedupDecision
	chunkHash string
}

func (v verdict) Process(_ context.Context, img *domain.ImageRecord) (dedup.DedupDecision, error) {
	img.ChunkHash = v.chunkHash
	return v.decision, nil
}

func chainOf(v verdict) *dedup.DedupChain { return dedup.NewDedupChain(v) }

func TestSplitBasenameCollisionsKeepsFirst(t *testing.T) {
	a, b, c := filepath.Join("a", "x.jpg"), filepath.Join("b", "y.jpg"), filepath.Join("c", "x.jpg")
	unique, collisions := splitBasenameCollisions([]string{a, b, c})
	if !slices.Equal(unique, []string{a, b}) || !slices.Equal(collisions, []string{c}) {
		t.Fatalf("unique = %v, collisions = %v", unique, collisions)
	}
}

func TestProcessImageSoftDedupWritesOnlyMetadata(t *testing.T) {
	clients, dynamo, s3 := fakeClients()
	path := writePNG(t, t.TempDir(), "dup.png", 10)

	img, err := processImage(context.Background(), clients, chainOf(verdict{decision: dedup.DecisionSoftDedup}), path)
	if err != nil {
		t.Fatal(err)
	}
	if !img.UploadSkipped {
		t.Fatal("soft-dedup image was not marked as skipped")
	}
	raw, ok := s3.Metadata("dup.png.json")
	if !ok {
		t.Fatal("metadata JSON not written")
	}
	var meta map[string]any
	if err := json.Unmarshal(raw, &meta); err != nil || meta["soft_dedup"] != true {
		t.Fatalf("metadata = %s (%v)", raw, err)
	}
	if _, ok := s3.Payload("dup.png"); ok {
		t.Fatal("payload uploaded for a soft-dedup image")
	}
	if calls := dynamo.Calls(); len(calls) != 0 {
		t.Fatalf("dynamo calls = %v, want none", calls)
	}
}

func TestProcessImageAcceptFullUploadsAndIndexes(t *testing.T) {
	clients, dynamo, s3 := fakeClients()
	path := writePNG(t, t.TempDir(), "new.png", 20)
	body, _ := os.ReadFile(path)

	img, err := processImage(context.Background(), clients, chainOf(verdict{decision: dedup.DecisionAcceptFull, chunkHash: "c1"}), path)
	if err != nil {
		t.Fatal(err)
	}
	if got, ok := s3.Payload("new.png"); !ok || !bytes.Equal(got, body) {
		t.Fatal("payload missing or altered")
	}
	file, ok := dynamo.File("new.png")
	if !ok || file.S3Key != "payloads/new.png" || file.FullHash != img.FullHash || file.ChunkHash != "c1" {
		t.Fatalf("FILE# record = %+v, found = %v", file, ok)
	}
	if rec, ok := dynamo.Chunk("c1", img.FullHash); !ok || rec.S3Key != "payloads/new.png" || rec.FileName != "new.png" {
		t.Fatalf("CHUNK# record = %+v, found = %v", rec, ok)
	}
	if names := stageNames(img); !slices.Contains(names, "upload") {
		t.Fatalf("stages = %v, want an upload stage", names)
	}
}

func TestUploadFailureWritesNoIndex(t *testing.T) {
	clients, dynamo, s3 := fakeClients()
	s3.Fail["UploadPayload"] = errors.New("s3 unavailable")
	path := writePNG(t, t.TempDir(), "a.png", 30)

	_, err := processImage(context.Background(), clients, chainOf(verdict{decision: dedup.DecisionAcceptFull, chunkHash: "c1"}), path)
	if err == nil {
		t.Fatal("upload error was swallowed")
	}
	if n := dynamo.CallCount("PutFileByName") + dynamo.CallCount("PutChunkFull"); n != 0 {
		t.Fatalf("index written after a failed upload (%d calls)", n)
	}
}

func TestUploadImageComputesMissingFullHash(t *testing.T) {
	clients, dynamo, _ := fakeClients()
	path := writePNG(t, t.TempDir(), "a.png", 40)
	body, _ := os.ReadFile(path)
	img := &domain.ImageRecord{FileName: "a.png", FilePath: path, ChunkHash: "c1"}

	if err := uploadImage(context.Background(), clients, img, "payloads/a.png"); err != nil {
		t.Fatal(err)
	}
	if want := sha256Hex(body); img.FullHash != want {
		t.Fatalf("full_hash = %q, want %q", img.FullHash, want)
	}
	if _, ok := dynamo.Chunk("c1", img.FullHash); !ok {
		t.Fatal("CHUNK# record missing")
	}
}

// K2: a later run overwrites a.png with other content. The CHUNK# record of
// the old content must go, or a later copy of the old content would be
// reported as a duplicate of the object that now holds the new content.
func TestOverwrittenNameDeletesStaleChunkRecord(t *testing.T) {
	clients, dynamo, _ := fakeClients()
	dynamo.SeedFile("a.png", storage.FileMeta{S3Key: "payloads/a.png", ChunkHash: "c-old", FullHash: "h-old"})
	dynamo.SeedChunk("c-old", "h-old", storagetest.ChunkRecord{S3Key: "payloads/a.png", FileName: "a.png"})
	path := writePNG(t, t.TempDir(), "a.png", 50)
	img := &domain.ImageRecord{FileName: "a.png", FilePath: path, ChunkHash: "c-new"}

	if err := uploadImage(context.Background(), clients, img, "payloads/a.png"); err != nil {
		t.Fatal(err)
	}
	if _, ok := dynamo.Chunk("c-old", "h-old"); ok {
		t.Fatal("stale CHUNK# record of the overwritten content is still there")
	}
	if _, ok := dynamo.Chunk("c-new", img.FullHash); !ok {
		t.Fatal("CHUNK# record of the new content missing")
	}
	if file, _ := dynamo.File("a.png"); file.ChunkHash != "c-new" || file.FullHash != img.FullHash {
		t.Fatalf("FILE# record not updated: %+v", file)
	}
}

func TestOverwriteWithSameContentKeepsChunkRecord(t *testing.T) {
	clients, dynamo, _ := fakeClients()
	path := writePNG(t, t.TempDir(), "a.png", 60)
	body, _ := os.ReadFile(path)
	h := sha256Hex(body)
	dynamo.SeedFile("a.png", storage.FileMeta{S3Key: "payloads/a.png", ChunkHash: "c1", FullHash: h})
	img := &domain.ImageRecord{FileName: "a.png", FilePath: path, ChunkHash: "c1"}

	if err := uploadImage(context.Background(), clients, img, "payloads/a.png"); err != nil {
		t.Fatal(err)
	}
	if n := dynamo.CallCount("DeleteChunkFull"); n != 0 {
		t.Fatalf("DeleteChunkFull called %d times for unchanged content", n)
	}
	if _, ok := dynamo.Chunk("c1", h); !ok {
		t.Fatal("CHUNK# record missing")
	}
}

func TestFirstUploadDeletesNothing(t *testing.T) {
	clients, dynamo, _ := fakeClients()
	path := writePNG(t, t.TempDir(), "a.png", 70)
	img := &domain.ImageRecord{FileName: "a.png", FilePath: path, ChunkHash: "c1"}

	if err := uploadImage(context.Background(), clients, img, "payloads/a.png"); err != nil {
		t.Fatal(err)
	}
	if n := dynamo.CallCount("DeleteChunkFull"); n != 0 {
		t.Fatalf("DeleteChunkFull called %d times on a first upload", n)
	}
}

func TestRetireReplacedSkipsSameKey(t *testing.T) {
	clients, dynamo, s3 := fakeClients()
	img := &domain.ImageRecord{FileName: "a.png", ReplaceExisting: true, ExistingImageKey: "a.png"}

	if err := retireReplaced(context.Background(), clients, img); err != nil {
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

	if err := retireReplaced(context.Background(), clients, img); err != nil {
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

	if err := retireReplaced(context.Background(), clients, img); err != nil {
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

func stageNames(img *domain.ImageRecord) []string {
	names := make([]string, len(img.Stages))
	for i, s := range img.Stages {
		names[i] = s.Name
	}
	return names
}

func sha256Hex(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// K3: the metadata JSON of a bit-identical copy names the kept object.
func TestSoftDedupMetadataNamesKeptObject(t *testing.T) {
	clients, _, s3 := fakeClients()
	path := writePNG(t, t.TempDir(), "copy.png", 15)
	chain := dedup.NewDedupChain(keptCopy{})

	if _, err := processImage(context.Background(), clients, chain, path); err != nil {
		t.Fatal(err)
	}
	raw, _ := s3.Metadata("copy.png.json")
	var meta map[string]any
	if err := json.Unmarshal(raw, &meta); err != nil {
		t.Fatal(err)
	}
	if meta["existing_s3_key"] != "payloads/original.png" {
		t.Fatalf("metadata = %s", raw)
	}
}

type keptCopy struct{}

func (keptCopy) Process(_ context.Context, img *domain.ImageRecord) (dedup.DedupDecision, error) {
	img.ExistingS3Key = "payloads/original.png"
	return dedup.DecisionSoftDedup, nil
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
	if _, err := loadImageRecord(big); err == nil || !strings.Contains(err.Error(), "limit") {
		t.Fatalf("err = %v, want pixel-limit error", err)
	}
	ok := filepath.Join(dir, "ok.png")
	if err := os.WriteFile(ok, pngWithHeaderSize(t, 5000, 5000), 0o600); err != nil {
		t.Fatal(err)
	}
	img, err := loadImageRecord(ok)
	if err != nil || img.Width != 5000 || img.Height != 5000 {
		t.Fatalf("25 Mpx header: img = %+v, err = %v", img, err)
	}
}
