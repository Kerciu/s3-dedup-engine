package grpcclient

import (
	"bytes"
	"context"
	"errors"
	"io"
	"log/slog"
	"net"
	"os"
	"sync"
	"testing"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/test/bufconn"

	"s3-dedup-engine/services/gateway/internal/constants"
	pb "s3-dedup-engine/services/gateway/pb"
)

func TestMain(m *testing.M) {
	slog.SetDefault(slog.New(slog.NewTextHandler(io.Discard, nil)))
	os.Exit(m.Run())
}

// recordingServer keeps every received chunk. With readLimit > 0 it answers
// after that many chunks without draining the stream, like a worker that
// rejects early.
type recordingServer struct {
	pb.UnimplementedImageDedupServiceServer
	readLimit int
	resp      *pb.ProcessImageResponse

	mu     sync.Mutex
	chunks []*pb.ImageChunk
}

func (s *recordingServer) ProcessImageStream(stream grpc.ClientStreamingServer[pb.ImageChunk, pb.ProcessImageResponse]) error {
	for {
		s.mu.Lock()
		done := s.readLimit > 0 && len(s.chunks) >= s.readLimit
		s.mu.Unlock()
		if done {
			break
		}
		chunk, err := stream.Recv()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return err
		}
		s.mu.Lock()
		s.chunks = append(s.chunks, chunk)
		s.mu.Unlock()
	}
	return stream.SendAndClose(s.resp)
}

func (s *recordingServer) received() []*pb.ImageChunk {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]*pb.ImageChunk(nil), s.chunks...)
}

func dialTestServer(t *testing.T, srv *recordingServer) *DedupClient {
	t.Helper()
	lis := bufconn.Listen(32 << 20)
	gs := grpc.NewServer(grpc.MaxRecvMsgSize(8 << 20))
	pb.RegisterImageDedupServiceServer(gs, srv)
	go func() { _ = gs.Serve(lis) }()
	t.Cleanup(gs.Stop)

	conn, err := grpc.NewClient("passthrough:///bufnet",
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) { return lis.DialContext(ctx) }),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		t.Fatal(err)
	}
	client := &DedupClient{conn: conn, client: pb.NewImageDedupServiceClient(conn)}
	t.Cleanup(func() { _ = client.Close() })
	return client
}

func okResponse() *pb.ProcessImageResponse {
	return &pb.ProcessImageResponse{Status: constants.StatusInserted, Distance: 0.7, QualityScore: 0.3}
}

func TestSendChunksPutsMetadataOnlyInFirstMessage(t *testing.T) {
	srv := &recordingServer{resp: okResponse()}
	client := dialTestServer(t, srv)
	body := bytes.Repeat([]byte{7}, 3<<20)

	if _, err := client.ProcessImage(context.Background(), "a.jpg", int64(len(body)), 0.6, bytes.NewReader(body)); err != nil {
		t.Fatal(err)
	}
	chunks := srv.received()
	if len(chunks) < 2 {
		t.Fatalf("got %d chunks, want at least 2", len(chunks))
	}
	first := chunks[0]
	if first.GetImageKey() != "a.jpg" || first.GetTotalSize() != int64(len(body)) || first.GetThreshold() != float32(0.6) {
		t.Fatalf("first chunk metadata = %q / %d / %v", first.GetImageKey(), first.GetTotalSize(), first.GetThreshold())
	}
	for i, c := range chunks[1:] {
		if c.GetImageKey() != "" || c.GetTotalSize() != 0 || c.GetThreshold() != 0 {
			t.Fatalf("chunk %d repeats metadata", i+1)
		}
	}
}

// eq:message-count: ceil(5 MiB / 2 MiB) = 3 messages of 2, 2 and 1 MiB.
func TestSendChunksSplits5MiBIntoThreeMessages(t *testing.T) {
	srv := &recordingServer{resp: okResponse()}
	client := dialTestServer(t, srv)
	body := make([]byte, 5<<20)
	for i := range body {
		body[i] = byte(i)
	}

	if _, err := client.ProcessImage(context.Background(), "a.jpg", int64(len(body)), 0.6, bytes.NewReader(body)); err != nil {
		t.Fatal(err)
	}
	chunks := srv.received()
	want := []int{2 << 20, 2 << 20, 1 << 20}
	if len(chunks) != len(want) {
		t.Fatalf("got %d messages, want %d", len(chunks), len(want))
	}
	var joined []byte
	for i, c := range chunks {
		if len(c.GetData()) != want[i] {
			t.Fatalf("message %d has %d bytes, want %d", i, len(c.GetData()), want[i])
		}
		joined = append(joined, c.GetData()...)
	}
	if !bytes.Equal(joined, body) {
		t.Fatal("reassembled stream differs from the body")
	}
}

func TestSendChunksEmptyBodyFails(t *testing.T) {
	client := dialTestServer(t, &recordingServer{resp: okResponse()})
	if _, err := client.ProcessImage(context.Background(), "a.jpg", 0, 0.6, bytes.NewReader(nil)); err == nil {
		t.Fatal("empty body accepted")
	}
}

// A worker may answer before reading the whole stream; Send then returns
// io.EOF and the client must still read the response.
func TestEarlyEOFStillReceivesResponse(t *testing.T) {
	resp := &pb.ProcessImageResponse{Status: constants.StatusDuplicateRejected, Distance: 0.1, ExistingImageKey: "kept.jpg"}
	client := dialTestServer(t, &recordingServer{readLimit: 1, resp: resp})
	body := make([]byte, 7<<20)

	got, err := client.ProcessImage(context.Background(), "a.jpg", int64(len(body)), 0.6, bytes.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if got.Status != constants.StatusDuplicateRejected || got.ExistingImageKey != "kept.jpg" || got.Distance != 0.1 {
		t.Fatalf("result = %+v", got)
	}
}

func TestResultFieldsAreMapped(t *testing.T) {
	resp := &pb.ProcessImageResponse{Status: constants.StatusReplaced, QualityScore: 0.9, Distance: 0.2, ExistingImageKey: "old.jpg"}
	client := dialTestServer(t, &recordingServer{resp: resp})

	got, err := client.ProcessImage(context.Background(), "new.jpg", 3, 0.6, bytes.NewReader([]byte("abc")))
	if err != nil {
		t.Fatal(err)
	}
	want := DedupResult{Status: constants.StatusReplaced, QualityScore: 0.9, Distance: 0.2, ExistingImageKey: "old.jpg"}
	if got != want {
		t.Fatalf("result = %+v, want %+v", got, want)
	}
}
