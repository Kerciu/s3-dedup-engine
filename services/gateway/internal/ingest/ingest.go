// Package ingest holds the final writes of an accepted image: the hashes the
// index needs, the DynamoDB records after the payload upload, and the removal
// of an object that a better copy replaced. The CLI and the Lambda handler
// share it so both write the same records in the same order.
package ingest

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"image"
	// Registered here, not only in cmd/gateway, so that every binary using
	// LoadImageRecord (the CLI and the Lambda) decodes JPEG and PNG headers.
	_ "image/jpeg"
	_ "image/png"
	"io"
	"log/slog"
	"os"
	"path/filepath"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/storage"
)

// LoadImageRecord reads the file header and builds the record the dedup stages
// start from. It refuses images above constants.MaxImagePixels.
func LoadImageRecord(path string) (*domain.ImageRecord, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, fmt.Errorf("open image: %w", err)
	}
	defer f.Close()

	stat, err := f.Stat()
	if err != nil {
		return nil, fmt.Errorf("stat image: %w", err)
	}

	cfg, _, err := image.DecodeConfig(f)
	if err != nil {
		return nil, fmt.Errorf("decode image config: %w", err)
	}
	// The header is enough to refuse a decompression bomb before any stage
	// reads the file or the AI worker decodes it.
	if pixels := int64(cfg.Width) * int64(cfg.Height); pixels > constants.MaxImagePixels {
		return nil, fmt.Errorf("image has %d pixels, limit is %d", pixels, constants.MaxImagePixels)
	}

	fileName := filepath.Base(path)
	return &domain.ImageRecord{
		ID:        fileName,
		FilePath:  path,
		FileName:  fileName,
		Width:     cfg.Width,
		Height:    cfg.Height,
		SizeBytes: stat.Size(),
	}, nil
}

// FillHashes computes the FullHash and ChunkHash that the dedup stages did not
// leave on img. r is at position 0 when it returns.
func FillHashes(img *domain.ImageRecord, r io.ReadSeeker) error {
	if img.FullHash == "" {
		h := sha256.New()
		if _, err := io.Copy(h, r); err != nil {
			return fmt.Errorf("hash image before upload: %w", err)
		}
		img.FullHash = hex.EncodeToString(h.Sum(nil))
		slog.Debug("computed full hash during upload", "file", img.FileName, "full_hash", img.FullHash)
		if _, err := r.Seek(0, io.SeekStart); err != nil {
			return fmt.Errorf("seek image for upload: %w", err)
		}
	}
	if img.ChunkHash == "" {
		chunkBytes, chunkErr := readChunkForIndex(r)
		if chunkErr == nil {
			sum := sha256.Sum256(chunkBytes)
			img.ChunkHash = hex.EncodeToString(sum[:])
			slog.Debug("computed chunk hash during upload", "file", img.FileName, "chunk_hash", img.ChunkHash)
		}
		if _, err := r.Seek(0, io.SeekStart); err != nil {
			return fmt.Errorf("seek image for upload: %w", err)
		}
	}
	return nil
}

// IndexImage writes the DynamoDB records for a payload already uploaded under
// s3Key and removes the content index of an object it overwrote.
func IndexImage(ctx context.Context, clients *storage.Clients, img *domain.ImageRecord, s3Key string) error {
	prior, overwritten, err := clients.Dynamo.PutFileByName(ctx, img.FileName, storage.FileMeta{
		S3Key:     s3Key,
		Width:     img.Width,
		Height:    img.Height,
		SizeBytes: img.SizeBytes,
		ChunkHash: img.ChunkHash,
		FullHash:  img.FullHash,
	})
	if err != nil {
		return fmt.Errorf("index file name: %w", err)
	}
	slog.Debug("indexed file name in dynamodb", "file", img.FileName, "s3_key", s3Key)

	if img.ChunkHash != "" && img.FullHash != "" {
		if err := clients.Dynamo.PutChunkFull(ctx, img.ChunkHash, img.FullHash, s3Key, img.FileName); err != nil {
			return fmt.Errorf("index chunk+full: %w", err)
		}
		slog.Debug("indexed chunk+full in dynamodb",
			"chunk_hash", img.ChunkHash,
			"full_hash", img.FullHash,
		)
	}

	// The upload replaced the object under this name. If its content differs,
	// the old CHUNK#/FULL# record still points at this key and would mark a
	// later copy of the old content as a duplicate of the new one.
	if overwritten && staleContentIndex(prior, img) {
		if err := clients.Dynamo.DeleteChunkFull(ctx, prior.ChunkHash, prior.FullHash); err != nil {
			return fmt.Errorf("delete overwritten chunk index: %w", err)
		}
		slog.Info("removed content index of overwritten object",
			"file", img.FileName,
			"chunk_hash", prior.ChunkHash,
			"full_hash", prior.FullHash,
		)
	}
	return nil
}

// staleContentIndex reports whether the overwritten FILE# record names a
// CHUNK#/FULL# entry other than the one just written for img.
func staleContentIndex(prior storage.FileMeta, img *domain.ImageRecord) bool {
	if prior.ChunkHash == "" || prior.FullHash == "" {
		return false
	}
	return prior.ChunkHash != img.ChunkHash || prior.FullHash != img.FullHash
}

func readChunkForIndex(r io.ReadSeeker) ([]byte, error) {
	buf := make([]byte, constants.ChunkFallbackBytes)
	n, err := io.ReadFull(r, buf)
	if err != nil && err != io.EOF && err != io.ErrUnexpectedEOF {
		return nil, err
	}
	return buf[:n], nil
}

// RetireReplaced deletes the incumbent object and its indexes when img
// replaced it under another key.
func RetireReplaced(ctx context.Context, clients *storage.Clients, img *domain.ImageRecord) error {
	if !img.ReplaceExisting || img.ExistingImageKey == "" || img.ExistingImageKey == img.FileName {
		return nil
	}
	prior, found, err := clients.Dynamo.GetFileByName(ctx, img.ExistingImageKey)
	if err != nil {
		return fmt.Errorf("lookup replaced file: %w", err)
	}
	if err := clients.S3.DeleteObject(ctx, img.ExistingImageKey); err != nil {
		return fmt.Errorf("delete replaced payload: %w", err)
	}
	if err := clients.S3.DeleteMetadata(ctx, img.ExistingImageKey+".json"); err != nil {
		return fmt.Errorf("delete replaced metadata: %w", err)
	}
	if err := clients.Dynamo.DeleteFileByName(ctx, img.ExistingImageKey); err != nil {
		return fmt.Errorf("delete replaced file index: %w", err)
	}
	if found && prior.ChunkHash != "" && prior.FullHash != "" {
		if err := clients.Dynamo.DeleteChunkFull(ctx, prior.ChunkHash, prior.FullHash); err != nil {
			return fmt.Errorf("delete replaced chunk index: %w", err)
		}
	}
	slog.Info("retired replaced object",
		"key", img.ExistingImageKey,
		"deleted_bytes", img.DeletedBytes,
	)
	return nil
}
