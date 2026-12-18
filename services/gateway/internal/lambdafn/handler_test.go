package lambdafn

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"image"
	"image/color"
	"image/png"
	"io"
	"log/slog"
	"os"
	"reflect"
	"sort"
	"sync"
	"testing"
	"time"

	"github.com/aws/aws-lambda-go/events"
	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/sqs"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/storage"
	"s3-dedup-engine/services/gateway/internal/storage/storagetest"
)

const (
	testBucket      = "dedup-bucket"
	testIncomingARN = "arn:aws:sqs:eu-central-1:111111111111:dedup-incoming"
	testResultsARN  = "arn:aws:sqs:eu-central-1:111111111111:dedup-results"
	testSemanticURL = "https://sqs.eu-central-1.amazonaws.com/111111111111/dedup-semantic"
)

func TestMain(m *testing.M) {
	slog.SetDefault(slog.New(slog.NewTextHandler(io.Discard, nil)))
	os.Exit(m.Run())
}

type fakeSQS struct {
	mu   sync.Mutex
	sent []*sqs.SendMessageInput
	err  error
}

func (f *fakeSQS) SendMessage(_ context.Context, in *sqs.SendMessageInput, _ ...func(*sqs.Options)) (*sqs.SendMessageOutput, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.err != nil {
		return nil, f.err
	}
	f.sent = append(f.sent, in)
	return &sqs.SendMessageOutput{MessageId: aws.String("m")}, nil
}

func (f *fakeSQS) requests(t *testing.T) []SemanticRequest {
	t.Helper()
	f.mu.Lock()
	defer f.mu.Unlock()
	var out []SemanticRequest
	for _, in := range f.sent {
		if aws.ToString(in.QueueUrl) != testSemanticURL {
			t.Fatalf("sent to %q", aws.ToString(in.QueueUrl))
		}
		var req SemanticRequest
		if err := json.Unmarshal([]byte(aws.ToString(in.MessageBody)), &req); err != nil {
			t.Fatal(err)
		}
		out = append(out, req)
	}
	return out
}

type fixture struct {
	h       *Handler
	s3      *storagetest.S3
	dynamo  *storagetest.Dynamo
	inc     *storagetest.Incoming
	idem    *storagetest.Idempotency
	sqs     *fakeSQS
	tempDir string
}

func newFixture(t *testing.T) *fixture {
	t.Helper()
	f := &fixture{
		s3:      storagetest.NewS3(),
		dynamo:  storagetest.NewDynamo(),
		inc:     storagetest.NewIncoming(),
		idem:    storagetest.NewIdempotency(),
		sqs:     &fakeSQS{},
		tempDir: t.TempDir(),
	}
	cfg := Config{
		Bucket:           testBucket,
		Table:            "dedup-table",
		SemanticQueueURL: testSemanticURL,
		IncomingQueueARN: testIncomingARN,
		ResultsQueueARN:  testResultsARN,
		Threshold:        0.6,
		Lease:            15 * time.Minute,
		TempDir:          f.tempDir,
	}
	adapters := &storage.LambdaAdapters{
		Clients:     &storage.Clients{S3: f.s3, Dynamo: f.dynamo},
		Incoming:    f.inc,
		Idempotency: f.idem,
	}
	f.h = NewHandler(cfg, adapters, f.sqs)
	return f
}

func (f *fixture) handle(t *testing.T, msgs ...events.SQSMessage) []string {
	t.Helper()
	resp, err := f.h.Handle(context.Background(), events.SQSEvent{Records: msgs})
	if err != nil {
		t.Fatalf("Handle returned an error: %v", err)
	}
	failed := []string{}
	for _, item := range resp.BatchItemFailures {
		failed = append(failed, item.ItemIdentifier)
	}
	return failed
}

func (f *fixture) assertTempDirEmpty(t *testing.T) {
	t.Helper()
	entries, err := os.ReadDir(f.tempDir)
	if err != nil {
		t.Fatal(err)
	}
	if len(entries) != 0 {
		t.Fatalf("temp files left behind: %v", entries)
	}
}

func incomingMsg(t *testing.T, id string, records ...s3Record) events.SQSMessage {
	return events.SQSMessage{MessageId: id, EventSourceARN: testIncomingARN, Body: s3Body(t, testBucket, records...)}
}

func resultMsg(t *testing.T, id string, res SemanticResult) events.SQSMessage {
	t.Helper()
	body, err := json.Marshal(res)
	if err != nil {
		t.Fatal(err)
	}
	return events.SQSMessage{MessageId: id, EventSourceARN: testResultsARN, Body: string(body)}
}

// pngBytes encodes a small image whose pixels depend on seed.
func pngBytes(t *testing.T, w, h int, seed uint8) []byte {
	t.Helper()
	img := image.NewRGBA(image.Rect(0, 0, w, h))
	for y := 0; y < h; y++ {
		for x := 0; x < w; x++ {
			img.Set(x, y, color.RGBA{uint8(x) + seed, uint8(y) * seed, seed, 255})
		}
	}
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

func status(f *fixture, key string) string {
	s, _ := f.idem.Status(key)
	return s
}

func TestBinaryStageSendsSemanticRequest(t *testing.T) {
	f := newFixture(t)
	data := pngBytes(t, 40, 30, 3)
	f.inc.Seed("incoming/red flower.png", data)

	failed := f.handle(t, incomingMsg(t, "m1", s3Record{"ObjectCreated:Put", "incoming/red+flower.png", "0A"}))
	if len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}
	reqs := f.sqs.requests(t)
	if len(reqs) != 1 {
		t.Fatalf("sent %d requests", len(reqs))
	}
	req := reqs[0]
	want := SemanticRequest{
		Bucket:         testBucket,
		Key:            "incoming/red flower.png",
		FileName:       "red flower.png",
		Sequencer:      "0A",
		IdempotencyKey: testBucket + "/incoming/red flower.png/0A",
		SizeBytes:      int64(len(data)),
		Width:          40,
		Height:         30,
		ChunkHash:      req.ChunkHash,
		FullHash:       req.FullHash,
		Threshold:      0.6,
	}
	if req != want {
		t.Fatalf("request %+v\nwant %+v", req, want)
	}
	if len(req.ChunkHash) != 64 || len(req.FullHash) != 64 {
		t.Fatalf("hashes not filled: %q %q", req.ChunkHash, req.FullHash)
	}
	if got := status(f, want.IdempotencyKey); got != constants.StatusInProgress {
		t.Fatalf("claim status %q", got)
	}
	if _, ok := f.inc.Object("incoming/red flower.png"); !ok {
		t.Fatal("binary stage must keep the incoming object for the final stage")
	}
	if f.s3.CallCount("UploadMetadata") != 0 || f.idem.CallCount("Complete") != 0 {
		t.Fatal("binary stage wrote final records")
	}
	f.assertTempDirEmpty(t)
}

func TestBinaryStageSkipsProcessedEvent(t *testing.T) {
	f := newFixture(t)
	f.inc.Seed("incoming/a.png", pngBytes(t, 8, 8, 1))
	key := testBucket + "/incoming/a.png/01"
	if err := f.idem.Complete(context.Background(), key); err != nil {
		t.Fatal(err)
	}

	failed := f.handle(t, incomingMsg(t, "m1", s3Record{"ObjectCreated:Put", "incoming/a.png", "01"}))
	if len(failed) != 0 {
		t.Fatalf("a duplicate delivery must succeed, failed: %v", failed)
	}
	if f.inc.CallCount("Download") != 0 || len(f.sqs.requests(t)) != 0 {
		t.Fatal("a processed event was processed again")
	}
}

func TestBinaryStageInProgressFailsRecord(t *testing.T) {
	f := newFixture(t)
	f.inc.Seed("incoming/a.png", pngBytes(t, 8, 8, 1))
	key := testBucket + "/incoming/a.png/01"
	if _, err := f.idem.Claim(context.Background(), key, time.Now(), time.Hour); err != nil {
		t.Fatal(err)
	}

	failed := f.handle(t, incomingMsg(t, "m1", s3Record{"ObjectCreated:Put", "incoming/a.png", "01"}))
	if !reflect.DeepEqual(failed, []string{"m1"}) {
		t.Fatalf("failed: %v", failed)
	}
	if f.inc.CallCount("Download") != 0 {
		t.Fatal("downloaded an object another invocation holds")
	}
}

func TestS3TestEventSucceeds(t *testing.T) {
	f := newFixture(t)
	msg := events.SQSMessage{MessageId: "m1", EventSourceARN: testIncomingARN, Body: `{"Service":"Amazon S3","Event":"s3:TestEvent","Bucket":"dedup-bucket"}`}
	if failed := f.handle(t, msg); len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}
	if len(f.idem.Calls()) != 0 {
		t.Fatal("test event touched idempotency")
	}
}

func TestBinaryStageMissingObjectCompletes(t *testing.T) {
	f := newFixture(t)
	failed := f.handle(t, incomingMsg(t, "m1", s3Record{"ObjectCreated:Put", "incoming/gone.png", "01"}))
	if len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}
	if got := status(f, testBucket+"/incoming/gone.png/01"); got != constants.StatusDone {
		t.Fatalf("status %q", got)
	}
	if len(f.sqs.requests(t)) != 0 {
		t.Fatal("sent a request for a missing object")
	}
	f.assertTempDirEmpty(t)
}

func TestPartialBatchFailure(t *testing.T) {
	f := newFixture(t)
	f.inc.Seed("incoming/a.png", pngBytes(t, 8, 8, 1))
	f.inc.Seed("incoming/c.png", pngBytes(t, 8, 8, 2))
	f.inc.Seed("incoming/notimage.png", []byte("plain text, not an image"))

	failed := f.handle(t,
		incomingMsg(t, "ok-1", s3Record{"ObjectCreated:Put", "incoming/a.png", "01"}),
		incomingMsg(t, "bad-image", s3Record{"ObjectCreated:Put", "incoming/notimage.png", "02"}),
		events.SQSMessage{MessageId: "bad-queue", EventSourceARN: "arn:aws:sqs:eu-central-1:1:other", Body: "{}"},
		events.SQSMessage{MessageId: "bad-json", EventSourceARN: testResultsARN, Body: "{"},
		incomingMsg(t, "ok-2", s3Record{"ObjectCreated:Put", "incoming/c.png", "03"}),
	)
	sort.Strings(failed)
	if want := []string{"bad-image", "bad-json", "bad-queue"}; !reflect.DeepEqual(failed, want) {
		t.Fatalf("failed %v, want %v", failed, want)
	}
	if n := len(f.sqs.requests(t)); n != 2 {
		t.Fatalf("sent %d requests, want 2", n)
	}
	if _, ok := f.idem.Status(testBucket + "/incoming/notimage.png/02"); ok {
		t.Fatal("failed record kept its claim")
	}
	f.assertTempDirEmpty(t)
}

func TestSendFailsOnceThenRetrySucceeds(t *testing.T) {
	f := newFixture(t)
	f.inc.Seed("incoming/a.png", pngBytes(t, 8, 8, 1))
	msg := incomingMsg(t, "m1", s3Record{"ObjectCreated:Put", "incoming/a.png", "01"})
	key := testBucket + "/incoming/a.png/01"

	f.sqs.err = errors.New("throttled")
	if failed := f.handle(t, msg); !reflect.DeepEqual(failed, []string{"m1"}) {
		t.Fatalf("first attempt failed: %v", failed)
	}
	if _, ok := f.idem.Status(key); ok {
		t.Fatal("failed attempt kept its claim; the redelivery would wait out the lease")
	}

	// SQS redelivers well inside the lease; the retry must run, not hit
	// ClaimInProgress.
	f.sqs.err = nil
	if failed := f.handle(t, msg); len(failed) != 0 {
		t.Fatalf("retry failed: %v", failed)
	}
	if n := len(f.sqs.requests(t)); n != 1 {
		t.Fatalf("sent %d requests", n)
	}
	if got := status(f, key); got != constants.StatusInProgress {
		t.Fatalf("status after retry %q", got)
	}
	f.assertTempDirEmpty(t)
}

func TestReleaseErrorStillFailsRecord(t *testing.T) {
	f := newFixture(t)
	f.inc.Seed("incoming/a.png", pngBytes(t, 8, 8, 1))
	f.sqs.err = errors.New("throttled")
	f.idem.Fail["Release"] = errors.New("dynamodb down")
	failed := f.handle(t, incomingMsg(t, "m1", s3Record{"ObjectCreated:Put", "incoming/a.png", "01"}))
	if !reflect.DeepEqual(failed, []string{"m1"}) {
		t.Fatalf("failed: %v", failed)
	}
	if f.idem.CallCount("Release") != 1 {
		t.Fatal("release not attempted")
	}
}

// semanticRound runs an object through the binary stage and returns the
// result message the semantic stage would send for it with status.
func semanticRound(t *testing.T, f *fixture, key, sequencer string, data []byte, res SemanticResult) SemanticResult {
	t.Helper()
	f.inc.Seed(key, data)
	before := len(f.sqs.requests(t))
	if failed := f.handle(t, incomingMsg(t, "in-"+sequencer, s3Record{"ObjectCreated:Put", key, sequencer})); len(failed) != 0 {
		t.Fatalf("binary stage failed: %v", failed)
	}
	reqs := f.sqs.requests(t)
	if len(reqs) != before+1 {
		t.Fatalf("binary stage sent %d requests", len(reqs)-before)
	}
	res.SemanticRequest = reqs[len(reqs)-1]
	return res
}

func TestFinalStageInserted(t *testing.T) {
	f := newFixture(t)
	data := pngBytes(t, 20, 10, 5)
	res := semanticRound(t, f, "incoming/new.png", "0B", data, SemanticResult{Status: constants.StatusInserted, Distance: 1, QualityScore: 0.7})

	if failed := f.handle(t, resultMsg(t, "r1", res)); len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}
	if got, ok := f.inc.Object("payloads/new.png"); !ok || !bytes.Equal(got, data) {
		t.Fatal("payload not copied")
	}
	if _, ok := f.inc.Object("incoming/new.png"); ok {
		t.Fatal("incoming object not deleted")
	}
	meta, ok := f.dynamo.File("new.png")
	if !ok || meta.S3Key != "payloads/new.png" || meta.FullHash != res.FullHash || meta.ChunkHash != res.ChunkHash || meta.Width != 20 {
		t.Fatalf("FILE# record %+v", meta)
	}
	if _, ok := f.dynamo.Chunk(res.ChunkHash, res.FullHash); !ok {
		t.Fatal("CHUNK#/FULL# record missing")
	}
	var written map[string]any
	raw, ok := f.s3.Metadata("new.png.json")
	if !ok {
		t.Fatal("metadata missing")
	}
	if err := json.Unmarshal(raw, &written); err != nil {
		t.Fatal(err)
	}
	if written["soft_dedup"] != false || written["file_name"] != "new.png" {
		t.Fatalf("metadata %v", written)
	}
	if got := status(f, res.IdempotencyKey); got != constants.StatusDone {
		t.Fatalf("status %q", got)
	}
	if calls := f.inc.Calls(); !reflect.DeepEqual(calls[len(calls)-2:], []string{"CopyToPayload", "Delete"}) {
		t.Fatalf("incoming calls %v", calls)
	}
}

func TestFinalStageDuplicateRejected(t *testing.T) {
	f := newFixture(t)
	res := semanticRound(t, f, "incoming/dup.png", "0C", pngBytes(t, 8, 8, 9), SemanticResult{
		Status: constants.StatusDuplicateRejected, Distance: 0.1, QualityScore: 0.2, ExistingImageKey: "orig.png",
	})

	if failed := f.handle(t, resultMsg(t, "r1", res)); len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}
	raw, ok := f.s3.Metadata("dup.png.json")
	if !ok {
		t.Fatal("metadata missing")
	}
	var written map[string]any
	if err := json.Unmarshal(raw, &written); err != nil {
		t.Fatal(err)
	}
	if written["soft_dedup"] != true || written["existing_image_key"] != "orig.png" {
		t.Fatalf("metadata %v", written)
	}
	if f.inc.CallCount("CopyToPayload") != 0 || f.dynamo.CallCount("PutFileByName") != 0 {
		t.Fatal("a rejected duplicate was stored")
	}
	if _, ok := f.inc.Object("incoming/dup.png"); ok {
		t.Fatal("incoming object not deleted")
	}
	if got := status(f, res.IdempotencyKey); got != constants.StatusDone {
		t.Fatalf("status %q", got)
	}
}

func TestFinalStageReplacedRetiresIncumbent(t *testing.T) {
	f := newFixture(t)
	old := []byte("old payload bytes, larger than nothing")
	f.s3.SeedPayload("old.png", old)
	f.s3.SeedMetadata("old.png.json", []byte(`{}`))
	f.dynamo.SeedFile("old.png", storage.FileMeta{S3Key: "payloads/old.png", ChunkHash: "c0", FullHash: "f0"})
	f.dynamo.SeedChunk("c0", "f0", storagetest.ChunkRecord{S3Key: "payloads/old.png", FileName: "old.png"})

	res := semanticRound(t, f, "incoming/better.png", "0D", pngBytes(t, 64, 64, 4), SemanticResult{
		Status: constants.StatusReplaced, Distance: 0.05, QualityScore: 0.9, ExistingImageKey: "old.png",
	})
	if failed := f.handle(t, resultMsg(t, "r1", res)); len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}

	if _, ok := f.inc.Object("payloads/better.png"); !ok {
		t.Fatal("payload not copied")
	}
	if _, ok := f.dynamo.File("better.png"); !ok {
		t.Fatal("new FILE# record missing")
	}
	if _, ok := f.s3.Payload("old.png"); ok {
		t.Fatal("incumbent payload not retired")
	}
	if _, ok := f.s3.Metadata("old.png.json"); ok {
		t.Fatal("incumbent metadata not retired")
	}
	if _, ok := f.dynamo.File("old.png"); ok {
		t.Fatal("incumbent FILE# not retired")
	}
	if _, ok := f.dynamo.Chunk("c0", "f0"); ok {
		t.Fatal("incumbent CHUNK# not retired")
	}
	if got := status(f, res.IdempotencyKey); got != constants.StatusDone {
		t.Fatalf("status %q", got)
	}
}

func TestFinalStageReplacedWithoutKeyFails(t *testing.T) {
	f := newFixture(t)
	res := semanticRound(t, f, "incoming/x.png", "0E", pngBytes(t, 8, 8, 6), SemanticResult{Status: constants.StatusReplaced})
	if failed := f.handle(t, resultMsg(t, "r1", res)); !reflect.DeepEqual(failed, []string{"r1"}) {
		t.Fatalf("failed: %v", failed)
	}
}

func TestFinalStageRejectsKeyOutsideIncoming(t *testing.T) {
	f := newFixture(t)
	f.s3.SeedPayload("old.png", []byte("stored payload"))
	res := SemanticResult{
		SemanticRequest: SemanticRequest{
			Bucket:         testBucket,
			Key:            "payloads/old.png",
			FileName:       "old.png",
			Sequencer:      "11",
			IdempotencyKey: "EVENT#x",
		},
		Status:   constants.StatusInserted,
		Distance: 1,
	}
	if failed := f.handle(t, resultMsg(t, "r1", res)); !reflect.DeepEqual(failed, []string{"r1"}) {
		t.Fatalf("failed: %v", failed)
	}
	if len(f.inc.Calls()) != 0 || f.s3.CallCount("UploadMetadata") != 0 || f.idem.CallCount("Complete") != 0 {
		t.Fatalf("a key outside incoming/ reached storage: incoming %v", f.inc.Calls())
	}
	if _, ok := f.s3.Payload("old.png"); !ok {
		t.Fatal("stored payload touched")
	}
}

func TestFinalStageUnknownStatusFails(t *testing.T) {
	f := newFixture(t)
	res := semanticRound(t, f, "incoming/x.png", "0F", pngBytes(t, 8, 8, 6), SemanticResult{Status: "maybe"})
	if failed := f.handle(t, resultMsg(t, "r1", res)); !reflect.DeepEqual(failed, []string{"r1"}) {
		t.Fatalf("failed: %v", failed)
	}
	if f.s3.CallCount("UploadMetadata") != 0 || f.idem.CallCount("Complete") != 0 {
		t.Fatal("an unknown status wrote records")
	}
}

func TestFinalStageMissingIncomingCompletes(t *testing.T) {
	f := newFixture(t)
	res := semanticRound(t, f, "incoming/x.png", "10", pngBytes(t, 8, 8, 6), SemanticResult{Status: constants.StatusInserted, Distance: 1})
	if err := f.inc.Delete(context.Background(), "incoming/x.png"); err != nil {
		t.Fatal(err)
	}

	if failed := f.handle(t, resultMsg(t, "r1", res)); len(failed) != 0 {
		t.Fatalf("NoSuchKey must not be retried, failed: %v", failed)
	}
	if f.dynamo.CallCount("PutFileByName") != 0 {
		t.Fatal("indexed an image whose payload was not copied")
	}
	if got := status(f, res.IdempotencyKey); got != constants.StatusDone {
		t.Fatalf("status %q", got)
	}
}

func TestRedeliveredResultIsHarmless(t *testing.T) {
	f := newFixture(t)
	res := semanticRound(t, f, "incoming/x.png", "11", pngBytes(t, 8, 8, 7), SemanticResult{Status: constants.StatusInserted, Distance: 1})
	if failed := f.handle(t, resultMsg(t, "r1", res), resultMsg(t, "r2", res)); len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}
	if n := f.dynamo.CallCount("PutFileByName"); n != 1 {
		t.Fatalf("indexed %d times", n)
	}
}

func TestHashDuplicateFinishesInBinaryStage(t *testing.T) {
	f := newFixture(t)
	data := pngBytes(t, 16, 16, 8)
	res := semanticRound(t, f, "incoming/first.png", "20", data, SemanticResult{Status: constants.StatusInserted, Distance: 1})
	if failed := f.handle(t, resultMsg(t, "r1", res)); len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}

	f.inc.Seed("incoming/copy.png", data)
	if failed := f.handle(t, incomingMsg(t, "m2", s3Record{"ObjectCreated:Put", "incoming/copy.png", "21"})); len(failed) != 0 {
		t.Fatalf("failed: %v", failed)
	}
	if n := len(f.sqs.requests(t)); n != 1 {
		t.Fatalf("a bit-identical copy went to the semantic stage (%d requests)", n)
	}
	raw, ok := f.s3.Metadata("copy.png.json")
	if !ok {
		t.Fatal("metadata missing")
	}
	var written map[string]any
	if err := json.Unmarshal(raw, &written); err != nil {
		t.Fatal(err)
	}
	if written["soft_dedup"] != true || written["existing_s3_key"] != "payloads/first.png" {
		t.Fatalf("metadata %v", written)
	}
	if _, ok := f.inc.Object("incoming/copy.png"); ok {
		t.Fatal("incoming copy not deleted")
	}
	if _, ok := f.inc.Object("payloads/copy.png"); ok {
		t.Fatal("hash duplicate stored a payload")
	}
	if got := status(f, testBucket+"/incoming/copy.png/21"); got != constants.StatusDone {
		t.Fatalf("status %q", got)
	}
	f.assertTempDirEmpty(t)
}

func TestSemanticResultJSONIsFlat(t *testing.T) {
	res := SemanticResult{SemanticRequest: SemanticRequest{Key: "incoming/a.png"}, Status: "inserted"}
	raw, err := json.Marshal(res)
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]any
	if err := json.Unmarshal(raw, &fields); err != nil {
		t.Fatal(err)
	}
	var keys []string
	for k := range fields {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	want := []string{
		"bucket", "chunk_hash", "distance", "existing_image_key", "file_name", "full_hash", "height",
		"idempotency_key", "key", "quality_score", "sequencer", "size_bytes", "status", "threshold", "width",
	}
	if !reflect.DeepEqual(keys, want) {
		t.Fatalf("keys %v", keys)
	}
}

func TestLoadConfig(t *testing.T) {
	env := map[string]string{
		constants.EnvDedupBucket:      "b",
		constants.EnvMetadataTable:    "t",
		constants.EnvSemanticQueueURL: "u",
		constants.EnvIncomingQueueARN: "i",
		constants.EnvResultsQueueARN:  "r",
	}
	get := func(k string) string { return env[k] }
	cfg, err := LoadConfig(get)
	if err != nil {
		t.Fatal(err)
	}
	if cfg.Threshold != constants.DefaultCosineThreshold || cfg.Lease != 300*time.Second {
		t.Fatalf("defaults %+v", cfg)
	}

	env[constants.EnvDedupThreshold] = "0.35"
	env[constants.EnvIdempotencyLeaseSeconds] = "60"
	cfg, err = LoadConfig(get)
	if err != nil || cfg.Threshold != 0.35 || cfg.Lease != time.Minute {
		t.Fatalf("cfg %+v err %v", cfg, err)
	}

	for _, bad := range []map[string]string{
		{constants.EnvDedupThreshold: "abc"},
		{constants.EnvDedupThreshold: "0"},
		{constants.EnvIdempotencyLeaseSeconds: "-1"},
		{constants.EnvResultsQueueARN: ""},
	} {
		saved := map[string]string{}
		for k, v := range bad {
			saved[k] = env[k]
			env[k] = v
		}
		if _, err := LoadConfig(get); err == nil {
			t.Errorf("%v: expected an error", bad)
		}
		for k, v := range saved {
			env[k] = v
		}
	}
}
