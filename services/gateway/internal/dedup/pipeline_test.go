package dedup

import (
	"context"
	"errors"
	"slices"
	"testing"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/grpcclient"
	"s3-dedup-engine/services/gateway/internal/storage"
	"s3-dedup-engine/services/gateway/internal/storage/storagetest"
)

type stubStage struct {
	id       string
	decision DedupDecision
	err      error
	trace    *[]string
}

func (s *stubStage) Process(_ context.Context, _ *domain.ImageRecord) (DedupDecision, error) {
	*s.trace = append(*s.trace, s.id)
	return s.decision, s.err
}

func TestChainRunsStagesInOrderAndStopsOnFirstDecision(t *testing.T) {
	cases := []struct {
		name     string
		stop     DedupDecision
		wantSoft bool
	}{
		{"soft_dedup", DecisionSoftDedup, true},
		{"accept_full", DecisionAcceptFull, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			var trace []string
			chain := NewDedupChain(
				&stubStage{id: "a", decision: DecisionContinue, trace: &trace},
				&stubStage{id: "b", decision: tc.stop, trace: &trace},
				&stubStage{id: "c", decision: DecisionSoftDedup, trace: &trace},
			)
			img := &domain.ImageRecord{}
			decision, err := chain.Execute(context.Background(), img)
			if err != nil {
				t.Fatal(err)
			}
			if !slices.Equal(trace, []string{"a", "b"}) {
				t.Fatalf("stages run = %v, want [a b]", trace)
			}
			if decision != tc.stop || img.SoftDedup != tc.wantSoft {
				t.Fatalf("decision = %v, soft_dedup = %v", decision, img.SoftDedup)
			}
			if got := stageDecisions(img); !slices.Equal(got, []string{"continue", tc.stop.String()}) {
				t.Fatalf("recorded decisions = %v", got)
			}
		})
	}
}

func TestChainAppendsTimingWithErrorAndStops(t *testing.T) {
	var trace []string
	boom := errors.New("dynamo unavailable")
	chain := NewDedupChain(
		&stubStage{id: "a", decision: DecisionContinue, trace: &trace},
		&stubStage{id: "b", err: boom, trace: &trace},
		&stubStage{id: "c", decision: DecisionAcceptFull, trace: &trace},
	)
	img := &domain.ImageRecord{}
	_, err := chain.Execute(context.Background(), img)
	if !errors.Is(err, boom) {
		t.Fatalf("err = %v, want wrapped %v", err, boom)
	}
	if !slices.Equal(trace, []string{"a", "b"}) {
		t.Fatalf("stages run = %v, want [a b]", trace)
	}
	if len(img.Stages) != 2 || img.Stages[0].Error != "" || img.Stages[1].Error != boom.Error() {
		t.Fatalf("stages = %+v", img.Stages)
	}
}

func TestChainReturnsAcceptFullWhenAllContinue(t *testing.T) {
	var trace []string
	chain := NewDedupChain(
		&stubStage{id: "a", decision: DecisionContinue, trace: &trace},
		&stubStage{id: "b", decision: DecisionContinue, trace: &trace},
	)
	img := &domain.ImageRecord{}
	decision, err := chain.Execute(context.Background(), img)
	if err != nil {
		t.Fatal(err)
	}
	if decision != DecisionAcceptFull || img.SoftDedup || len(img.Stages) != 2 {
		t.Fatalf("decision = %v, soft_dedup = %v, stages = %d", decision, img.SoftDedup, len(img.Stages))
	}
}

// The chain wired as in cmd/gateway has exactly three stages, and none of
// them reads the FILE#<name> record (K1: FileNameMatchPipeline removed).
func TestChainRecordsStageNamesChunkFullHashSimilarity(t *testing.T) {
	data := []byte("small image body, below the 512 KiB CDC minimum")
	cases := []struct {
		name          string
		seed          func(d *storagetest.Dynamo)
		wantNames     []string
		wantDecisions []string
		wantAICalls   int
	}{
		{
			name:          "no chunk candidates",
			seed:          func(*storagetest.Dynamo) {},
			wantNames:     []string{"chunk", "full_hash", "similarity"},
			wantDecisions: []string{"continue", "continue", "accept_full"},
			wantAICalls:   1,
		},
		{
			name: "chunk candidate without full match",
			seed: func(d *storagetest.Dynamo) {
				d.SeedChunk(sha256Hex(data), "other-full-hash", storagetest.ChunkRecord{S3Key: "payloads/x.jpg"})
			},
			wantNames:     []string{"chunk", "full_hash", "similarity"},
			wantDecisions: []string{"continue", "continue", "accept_full"},
			wantAICalls:   1,
		},
		{
			name: "bit-identical copy",
			seed: func(d *storagetest.Dynamo) {
				// Below the CDC minimum the first chunk is the whole file, so c = h.
				d.SeedChunk(sha256Hex(data), sha256Hex(data), storagetest.ChunkRecord{S3Key: "payloads/kept.jpg"})
			},
			wantNames:     []string{"chunk", "full_hash"},
			wantDecisions: []string{"continue", "soft_dedup"},
			wantAICalls:   0,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			dynamo := storagetest.NewDynamo()
			// A prior record under the same name must not influence the chain.
			dynamo.SeedFile("photo.jpg", storage.FileMeta{S3Key: "payloads/photo.jpg"})
			tc.seed(dynamo)
			ai := &fakeDeduper{result: grpcclient.DedupResult{Status: constants.StatusInserted, Distance: 1}}
			chain := NewDedupChain(
				NewChunkPipeline(dynamo),
				NewFullHashPipeline(dynamo),
				NewSimilarityPipeline(ai, storagetest.NewS3(), 0.60),
			)
			img := imageFile(t, "photo.jpg", data)

			if _, err := chain.Execute(context.Background(), img); err != nil {
				t.Fatal(err)
			}
			if got := stageNames(img); !slices.Equal(got, tc.wantNames) {
				t.Fatalf("stage names = %v, want %v", got, tc.wantNames)
			}
			if got := stageDecisions(img); !slices.Equal(got, tc.wantDecisions) {
				t.Fatalf("stage decisions = %v, want %v", got, tc.wantDecisions)
			}
			if n := dynamo.CallCount("GetFileByName"); n != 0 {
				t.Fatalf("chain read FILE# %d times; it must not", n)
			}
			if ai.calls != tc.wantAICalls {
				t.Fatalf("AI worker calls = %d, want %d", ai.calls, tc.wantAICalls)
			}
		})
	}
}
