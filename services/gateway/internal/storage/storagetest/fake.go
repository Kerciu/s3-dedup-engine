// Package storagetest provides in-memory implementations of
// storage.DynamoClient and storage.S3Client for unit tests.
//
// Both fakes record the name of every method call. An error placed in Fail
// under a method name is returned by that method instead of touching state.
package storagetest

import (
	"context"
	"fmt"
	"io"
	"sync"

	"s3-dedup-engine/services/gateway/internal/storage"
)

// ChunkRecord is one PK=CHUNK#<c>, SK=FULL#<h> index entry.
type ChunkRecord struct {
	S3Key    string
	FileName string
}

type chunkKey struct{ chunk, full string }

// Dynamo is an in-memory storage.DynamoClient.
type Dynamo struct {
	mu     sync.Mutex
	files  map[string]storage.FileMeta
	chunks map[chunkKey]ChunkRecord
	calls  []string
	Fail   map[string]error
}

var _ storage.DynamoClient = (*Dynamo)(nil)

func NewDynamo() *Dynamo {
	return &Dynamo{
		files:  map[string]storage.FileMeta{},
		chunks: map[chunkKey]ChunkRecord{},
		Fail:   map[string]error{},
	}
}

func (d *Dynamo) call(method string) error {
	d.calls = append(d.calls, method)
	return d.Fail[method]
}

func (d *Dynamo) GetFileByName(_ context.Context, fileName string) (storage.FileMeta, bool, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("GetFileByName"); err != nil {
		return storage.FileMeta{}, false, err
	}
	meta, ok := d.files[fileName]
	return meta, ok, nil
}

func (d *Dynamo) PutFileByName(_ context.Context, fileName string, meta storage.FileMeta) (storage.FileMeta, bool, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("PutFileByName"); err != nil {
		return storage.FileMeta{}, false, err
	}
	prior, existed := d.files[fileName]
	d.files[fileName] = meta
	return prior, existed, nil
}

func (d *Dynamo) DeleteFileByName(_ context.Context, fileName string) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("DeleteFileByName"); err != nil {
		return err
	}
	delete(d.files, fileName)
	return nil
}

func (d *Dynamo) QueryChunkCandidates(_ context.Context, chunkHash string) (bool, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("QueryChunkCandidates"); err != nil {
		return false, err
	}
	for k := range d.chunks {
		if k.chunk == chunkHash {
			return true, nil
		}
	}
	return false, nil
}

func (d *Dynamo) GetByChunkAndFull(_ context.Context, chunkHash, fullHash string) (string, bool, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("GetByChunkAndFull"); err != nil {
		return "", false, err
	}
	rec, ok := d.chunks[chunkKey{chunkHash, fullHash}]
	return rec.S3Key, ok, nil
}

func (d *Dynamo) PutChunkFull(_ context.Context, chunkHash, fullHash, s3Key, fileName string) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("PutChunkFull"); err != nil {
		return err
	}
	d.chunks[chunkKey{chunkHash, fullHash}] = ChunkRecord{S3Key: s3Key, FileName: fileName}
	return nil
}

func (d *Dynamo) DeleteChunkFull(_ context.Context, chunkHash, fullHash string) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("DeleteChunkFull"); err != nil {
		return err
	}
	delete(d.chunks, chunkKey{chunkHash, fullHash})
	return nil
}

// SeedFile stores a FILE#<name> record without recording a call.
func (d *Dynamo) SeedFile(fileName string, meta storage.FileMeta) {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.files[fileName] = meta
}

// SeedChunk stores a CHUNK#/FULL# record without recording a call.
func (d *Dynamo) SeedChunk(chunkHash, fullHash string, rec ChunkRecord) {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.chunks[chunkKey{chunkHash, fullHash}] = rec
}

func (d *Dynamo) File(fileName string) (storage.FileMeta, bool) {
	d.mu.Lock()
	defer d.mu.Unlock()
	meta, ok := d.files[fileName]
	return meta, ok
}

func (d *Dynamo) Chunk(chunkHash, fullHash string) (ChunkRecord, bool) {
	d.mu.Lock()
	defer d.mu.Unlock()
	rec, ok := d.chunks[chunkKey{chunkHash, fullHash}]
	return rec, ok
}

// ChunkCount returns the number of CHUNK#/FULL# records.
func (d *Dynamo) ChunkCount() int {
	d.mu.Lock()
	defer d.mu.Unlock()
	return len(d.chunks)
}

// Calls returns the recorded method names in call order.
func (d *Dynamo) Calls() []string {
	d.mu.Lock()
	defer d.mu.Unlock()
	return append([]string(nil), d.calls...)
}

func (d *Dynamo) CallCount(method string) int {
	return count(d.Calls(), method)
}

// S3 is an in-memory storage.S3Client. Keys are the bare keys the gateway
// passes in; the payloads/ and metadata/ prefixes live in separate maps.
type S3 struct {
	mu       sync.Mutex
	payloads map[string][]byte
	metadata map[string][]byte
	calls    []string
	Fail     map[string]error
}

var _ storage.S3Client = (*S3)(nil)

func NewS3() *S3 {
	return &S3{
		payloads: map[string][]byte{},
		metadata: map[string][]byte{},
		Fail:     map[string]error{},
	}
}

func (s *S3) call(method string) error {
	s.calls = append(s.calls, method)
	return s.Fail[method]
}

func (s *S3) UploadPayload(_ context.Context, key string, body io.Reader) error {
	data, readErr := io.ReadAll(body)
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.call("UploadPayload"); err != nil {
		return err
	}
	if readErr != nil {
		return readErr
	}
	s.payloads[key] = data
	return nil
}

func (s *S3) UploadMetadata(_ context.Context, key string, meta []byte) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.call("UploadMetadata"); err != nil {
		return err
	}
	s.metadata[key] = append([]byte(nil), meta...)
	return nil
}

func (s *S3) DeleteObject(_ context.Context, key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.call("DeleteObject"); err != nil {
		return err
	}
	delete(s.payloads, key)
	return nil
}

func (s *S3) DeleteMetadata(_ context.Context, key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.call("DeleteMetadata"); err != nil {
		return err
	}
	delete(s.metadata, key)
	return nil
}

func (s *S3) PayloadBytes(_ context.Context, key string) (int64, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.call("PayloadBytes"); err != nil {
		return 0, err
	}
	data, ok := s.payloads[key]
	if !ok {
		return 0, fmt.Errorf("s3 head %s: not found", key)
	}
	return int64(len(data)), nil
}

// SeedPayload stores a payload object without recording a call.
func (s *S3) SeedPayload(key string, data []byte) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.payloads[key] = append([]byte(nil), data...)
}

// SeedMetadata stores a metadata object without recording a call.
func (s *S3) SeedMetadata(key string, data []byte) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.metadata[key] = append([]byte(nil), data...)
}

func (s *S3) Payload(key string) ([]byte, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	data, ok := s.payloads[key]
	return data, ok
}

func (s *S3) Metadata(key string) ([]byte, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	data, ok := s.metadata[key]
	return data, ok
}

func (s *S3) Calls() []string {
	s.mu.Lock()
	defer s.mu.Unlock()
	return append([]string(nil), s.calls...)
}

func (s *S3) CallCount(method string) int {
	return count(s.Calls(), method)
}

func count(calls []string, method string) int {
	n := 0
	for _, c := range calls {
		if c == method {
			n++
		}
	}
	return n
}
