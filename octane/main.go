package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"image"
	_ "image/jpeg"
	"image/png"
	"io"
	"log"
	"mime"
	"net/http"
	"octane/pkg/exporter"
	"os"
	"os/signal"
	"path"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

var generatorRegistry = map[string]struct{}{}
var numberedSubdirRegex = regexp.MustCompile(`^([a-zA-Z]+)(\d+)$`)

func initJobRunner() {
	runnerOnce.Do(func() {
		jobQueue = make(chan queuedJob, 256)
		maxC := getenv("MAX_CONCURRENT_JOBS", "2")
		n, err := strconv.Atoi(maxC)
		if err != nil || n <= 0 {
			n = 2
		}
		jobSlots = make(chan struct{}, n)
		go func() {
			for q := range jobQueue {
				jobSlots <- struct{}{}
				go func(q queuedJob) {
					defer func() { <-jobSlots }()
					runJob(q.id, q.req)
				}(q)
			}
		}()
	})
}

func putJob(id string, j *Job) {
	jobMu.Lock()
	defer jobMu.Unlock()
	jobs[id] = j
}

func getJob(id string) (*Job, bool) {
	jobMu.Lock()
	defer jobMu.Unlock()
	j, ok := jobs[id]
	return j, ok
}

func updateJob(id string, fn func(*JobStatus)) {
	jobMu.Lock()
	defer jobMu.Unlock()
	if j, ok := jobs[id]; ok && j.Status != nil {
		fn(j.Status)
	}
}

func removeJob(id string) {
	jobMu.Lock()
	defer jobMu.Unlock()
	delete(jobs, id)
}

func enqueueJob(id string, req ExportRequest) {
	initJobRunner()
	select {
	case jobQueue <- queuedJob{id: id, req: req}:
	default:
		go func() { jobQueue <- queuedJob{id: id, req: req} }()
	}
}

func startExportHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	var req ExportRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid payload: "+err.Error(), http.StatusBadRequest)
		return
	}
	if req.Type == "" {
		http.Error(w, "missing type", http.StatusBadRequest)
		return
	}
	if req.Out.Prefix == "" {
		req.Out.Prefix = "frame"
	}
	if req.Out.Pad <= 0 {
		req.Out.Pad = 6
	}
	basePath := strings.TrimSpace(req.Path)
	if basePath == "" {
		basePath = getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
	}
	req.Path = basePath

	if req.Out.Subdir != "" {
		if unique, err := ensureUniqueNumberedSubdir(req.Path, req.Out.Subdir); err == nil {
			req.Out.Subdir = unique
		} else {
			log.Printf("ensureUniqueNumberedSubdir: %v", err)
		}
	}

	total, err := computeTotalFrames(&req)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	if total <= 0 {
		http.Error(w, "empty range", http.StatusBadRequest)
		return
	}

	id := newSessionID()
	ctx, cancel := context.WithCancel(context.Background())
	status := &JobStatus{
		ID:       id,
		Type:     req.Type,
		Subdir:   req.Out.Subdir,
		Total:    total,
		Done:     0,
		Saved:    0,
		Position: len(jobQueue) + len(jobSlots) + 1,
		State:    "queued",
		Started:  time.Now(),
		Updated:  time.Now(),
	}
	job := &Job{Ctx: ctx, Cancel: cancel, Req: req, Status: status}
	putJob(id, job)
	go writeSettingsSnapshot(id, &req)
	enqueueJob(id, req)
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]string{"jobId": id, "subdir": req.Out.Subdir})
}

func jobStatusHandler(w http.ResponseWriter, r *http.Request) {
	id := r.URL.Query().Get("id")
	if id == "" {
		http.Error(w, "missing id", http.StatusBadRequest)
		return
	}
	j, ok := getJob(id)
	if !ok {
		http.Error(w, "not found", http.StatusNotFound)
		return
	}
	updateJob(id, func(st *JobStatus) { st.Updated = time.Now() })
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(j.Status)
}

func cancelJobHandler(w http.ResponseWriter, r *http.Request) {
	id := r.URL.Query().Get("id")
	if id == "" {
		http.Error(w, "missing id", http.StatusBadRequest)
		return
	}
	j, ok := getJob(id)
	if !ok {
		http.Error(w, "not found", http.StatusNotFound)
		return
	}
	updateJob(id, func(st *JobStatus) {
		if st.State == "done" || st.State == "cancelled" || st.State == "error" {
			return
		}
		st.State = "cancelling"
		st.Updated = time.Now()
	})
	j.Cancel()
	w.WriteHeader(http.StatusOK)
}

func computeTotalFrames(req *ExportRequest) (int, error) {
	switch req.Type {
	case "glyphs-block", "glyphs-reel":
		var cfg GlyphExportSettings
		if len(req.ExportSettings) > 0 {
			if err := json.Unmarshal(req.ExportSettings, &cfg); err != nil {
				return 0, fmt.Errorf("invalid exportSettings: %w", err)
			}
		}
		from := cfg.FrameFrom
		to := cfg.FrameTo
		if to <= 0 && from <= 0 {
			from = req.Range.From
			to = req.Range.To
		}
		if to < from {
			from, to = to, from
		}
		if from <= 0 {
			from = 1
		}
		if to < from {
			to = from
		}
		return to - from + 1, nil
	case "strobos-footage":
		from := req.Range.From
		to := req.Range.To
		if to < from {
			from, to = to, from
		}
		if to < from {
			return 0, fmt.Errorf("invalid range")
		}
		return to - from + 1, nil
	case "gonia-mandelbrot":
		from := req.Range.From
		to := req.Range.To
		if to < from {
			from, to = to, from
		}
		if to < from {
			from = 0
			to = 0
		}
		return to - from + 1, nil
	default:
		return 0, fmt.Errorf("unknown type: %s", req.Type)
	}
}

func writeSettingsSnapshot(jobID string, req *ExportRequest) {
	meta := map[string]any{
		"jobId":     jobID,
		"createdAt": time.Now().Format(time.RFC3339),
		"type":      req.Type,
		"out":       req.Out,
		"range":     req.Range,
	}
	if req.Project != "" {
		meta["project"] = req.Project
	}
	if len(req.ExportSettings) > 0 {
		meta["exportSettings"] = json.RawMessage(req.ExportSettings)
	}
	if len(req.RenderState) > 0 {
		meta["renderState"] = json.RawMessage(req.RenderState)
	}
	if len(req.ReelsState) > 0 {
		meta["reelsState"] = json.RawMessage(req.ReelsState)
	}
	if len(req.Pipeline) > 0 {
		meta["pipeline"] = json.RawMessage(req.Pipeline)
	}
	if req.Gen.Name != "" {
		meta["gen"] = req.Gen
	}
	blob, _ := json.MarshalIndent(meta, "", "  ")
	_ = writeExportFile(req.Path, req.Out.Subdir, "settings.json", blob)
}

func markJobError(jobID, msg string) {
	updateJob(jobID, func(st *JobStatus) {
		st.State = "error"
		st.Error = msg
		st.Updated = time.Now()
	})
}

func runGlyphsJob(jobID string, req ExportRequest) {
	job, ok := getJob(jobID)
	if !ok {
		return
	}

	var settings GlyphExportSettings
	if len(req.ExportSettings) > 0 {
		if err := json.Unmarshal(req.ExportSettings, &settings); err != nil {
			markJobError(jobID, "invalid exportSettings: "+err.Error())
			return
		}
	}

	var render GlyphRenderState
	if len(req.RenderState) == 0 {
		markJobError(jobID, "missing renderState")
		return
	}
	if err := json.Unmarshal(req.RenderState, &render); err != nil {
		markJobError(jobID, "invalid renderState: "+err.Error())
		return
	}

	from := settings.FrameFrom
	to := settings.FrameTo
	if to <= 0 && from <= 0 {
		from = req.Range.From
		to = req.Range.To
	}
	if to < from {
		from, to = to, from
	}
	if from <= 0 {
		from = 1
	}
	if to < from {
		to = from
	}
	total := to - from + 1
	if total <= 0 {
		markJobError(jobID, "empty frame range")
		return
	}

	linesPerFrame := settings.LinesPerFrame
	if linesPerFrame <= 0 {
		linesPerFrame = 1
	}

	pad := req.Out.Pad
	if pad <= 0 {
		pad = 6
	}
	prefix := req.Out.Prefix
	if prefix == "" {
		prefix = "frame"
	}

	reelsMode := req.Type == "glyphs-reel"
	var reels exporter.GlyphReelsState
	if reelsMode {
		if len(req.ReelsState) == 0 {
			markJobError(jobID, "missing reelsState for glyphs-reel export")
			return
		}
		if err := json.Unmarshal(req.ReelsState, &reels); err != nil {
			markJobError(jobID, "invalid reelsState: "+err.Error())
			return
		}
		if len(reels.SampleLines) == 0 && render.Sample != "" {
			reels.SampleLines = strings.Split(render.Sample, "\n")
		}
	}

	basePath := strings.TrimSpace(req.Path)
	if basePath == "" {
		basePath = getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
	}

	ctx := job.Ctx
	for idx := 0; idx < total; idx++ {
		select {
		case <-ctx.Done():
			return
		default:
		}

		scrollPos := idx * linesPerFrame
		glyphReq := exporter.GlyphRenderRequest{
			Width:        render.W,
			Height:       render.H,
			Text:         render.Sample,
			FgColorHex:   render.FgColor,
			BgColorHex:   render.BgColor,
			ScrollPos:    scrollPos,
			CellW:        render.CellW,
			CellH:        render.CellH,
			Columns:      render.Columns,
			PadAllOn:     render.PadAllOn,
			GutterCols:   render.GutterCols,
			VSpacePx:     render.VSpacePx,
			WrapMode:     render.WrapMode,
			FontID:       render.FontID,
			FontManifest: render.FontManifest,
			FontPath:     render.FontPath,
			AlphaBG:      render.AlphaBG,
			HollowBG:     render.HollowBG,
			AlphaFG:      render.AlphaFG,
		}

		var img *image.RGBA
		var err error
		if reelsMode {
			img, err = exporter.RenderGlyphReelsFrame(&glyphReq, reels, idx)
		} else {
			img, err = exporter.RenderGlyphFrame(&glyphReq)
		}
		if err != nil {
			markJobError(jobID, err.Error())
			return
		}

		var buf bytes.Buffer
		if err := png.Encode(&buf, img); err != nil {
			markJobError(jobID, "encode png: "+err.Error())
			return
		}

		frameIndex := idx + 1
		frameNumber := from + idx
		filename := fmt.Sprintf("%s%0*d.png", prefix, pad, frameNumber)
		if err := writeExportFile(basePath, req.Out.Subdir, filename, buf.Bytes()); err != nil {
			markJobError(jobID, err.Error())
			return
		}

		updateJob(jobID, func(st *JobStatus) {
			st.Done = frameIndex
			st.Saved = frameIndex
			st.Updated = time.Now()
		})
	}
}

func runStrobosJob(jobID string, req ExportRequest) {
	markJobError(jobID, "strobos exports not implemented")
}

func runGoniaJob(jobID string, req ExportRequest) {
	markJobError(jobID, "gonia exports not implemented")
}

func runJob(jobID string, req ExportRequest) {
	j, ok := getJob(jobID)
	if !ok {
		return
	}
	updateJob(jobID, func(st *JobStatus) {
		st.State = "running"
		st.Updated = time.Now()
	})

	switch req.Type {
	case "glyphs-block", "glyphs-reel":
		runGlyphsJob(jobID, req)
	case "strobos-footage":
		runStrobosJob(jobID, req)
	case "gonia-mandelbrot":
		runGoniaJob(jobID, req)
	default:
		updateJob(jobID, func(st *JobStatus) {
			st.State = "error"
			st.Error = "unknown job type: " + req.Type
			st.Updated = time.Now()
		})
		return
	}

	// Mark job as done.
	select {
	case <-j.Ctx.Done():
		updateJob(jobID, func(st *JobStatus) {
			st.State = "cancelled"
			st.Updated = time.Now()
		})
	default:
		updateJob(jobID, func(st *JobStatus) {
			if st.State != "error" && st.State != "cancelling" {
				st.State = "done"
			}
			st.Updated = time.Now()
		})
	}
}

type ExportRequest struct {
	Type    string `json:"type"`
	Workers int    `json:"workers"`
	Path    string `json:"path"`
	Project string `json:"project"`
	Out     struct {
		Subdir string `json:"subdir"`
		Prefix string `json:"prefix"`
		Pad    int    `json:"pad"`
	} `json:"out"`
	Range struct {
		From int `json:"from"`
		To   int `json:"to"`
	} `json:"range"`
	ExportSettings json.RawMessage `json:"exportSettings"`
	RenderState    json.RawMessage `json:"renderState"`
	ReelsState     json.RawMessage `json:"reelsState"`
	Pipeline       json.RawMessage `json:"pipeline"`
	Gen            struct {
		Name   string          `json:"name"`
		Params json.RawMessage `json:"params"`
	} `json:"gen"`
}

type GlyphExportSettings struct {
	FrameFrom     int    `json:"frameFrom"`
	FrameTo       int    `json:"frameTo"`
	LinesPerFrame int    `json:"linesPerFrame"`
	ScrollMode    string `json:"scrollMode"`
}

type GlyphRenderState struct {
	W            int    `json:"w"`
	H            int    `json:"h"`
	Sample       string `json:"sample"`
	FgColor      string `json:"fgColor"`
	BgColor      string `json:"bgColor"`
	CellW        int    `json:"cellW"`
	CellH        int    `json:"cellH"`
	Columns      int    `json:"columns"`
	PadAllOn     bool   `json:"padAllOn"`
	GutterCols   int    `json:"gutterCols"`
	VSpacePx     int    `json:"vspacePx"`
	WrapMode     string `json:"wrapMode"`
	FontID       string `json:"fontId"`
	FontManifest string `json:"fontManifest"`
	FontPath     string `json:"fontPath"`
	AlphaBG      bool   `json:"alphaBG"`
	HollowBG     bool   `json:"hollowBG"`
	AlphaFG      bool   `json:"alphaFG"`
}

type StrobosConfig struct {
	Dir    string `json:"dir"`
	Prefix string `json:"prefix"`
	Pad    int    `json:"pad"`
	Width  int    `json:"width"`
	Height int    `json:"height"`
	Range  struct {
		From int `json:"from"`
		To   int `json:"to"`
	} `json:"range"`
	Levels  *exporter.LevelsConf  `json:"levels"`
	Mosaic  *exporter.MosaicConf  `json:"mosaic"`
	Poster  *exporter.PosterConf  `json:"posterize"`
	Palette *exporter.PaletteConf `json:"palette"`
}

type GoniaRenderState struct {
	W     int    `json:"w"`
	H     int    `json:"h"`
	CellW int    `json:"cellW"`
	CellH int    `json:"cellH"`
	FGHex string `json:"fgColor"`
	BGHex string `json:"bgColor"`
}

type JobStatus struct {
	ID       string    `json:"id"`
	Type     string    `json:"type"`
	Subdir   string    `json:"subdir"`
	Total    int       `json:"total"`
	Done     int       `json:"done"`
	Saved    int       `json:"saved"`
	Position int       `json:"position,omitempty"`
	State    string    `json:"state"` // queued|running|cancelling|cancelled|done|error
	Error    string    `json:"error,omitempty"`
	Started  time.Time `json:"started"`
	Updated  time.Time `json:"updated"`
}

type Job struct {
	Ctx    context.Context
	Cancel context.CancelFunc
	Req    ExportRequest
	Status *JobStatus
}

type queuedJob struct {
	id  string
	req ExportRequest
}

var (
	jobMu      sync.Mutex
	jobs       = map[string]*Job{}
	jobQueue   chan queuedJob
	jobSlots   chan struct{}
	runnerOnce sync.Once
)

func main() {
	port := getenv("PORT", "61234")
	bind := getenv("BIND_ADDR", "0.0.0.0")
	addr := bind + ":" + port

	mux := http.NewServeMux()
	// Extra MIME types for fonts
	_ = mime.AddExtensionType(".ttf", "font/ttf")
	_ = mime.AddExtensionType(".otf", "font/otf")
	_ = mime.AddExtensionType(".woff", "font/woff")
	_ = mime.AddExtensionType(".woff2", "font/woff2")

	// Serve static UI from ./web at root
	webDir := http.Dir("web")
	mux.HandleFunc("/api/save-png", savePngHandler)
	mux.HandleFunc("/api/save-file", saveFileHandler)
	mux.HandleFunc("/api/zip-dir", zipDirHandler)
	mux.HandleFunc("/api/save-base", saveBaseHandler)
	mux.HandleFunc("/api/render-glyph-frame", renderGlyphFrameHandler)
	mux.HandleFunc("/api/render-generator-frame", renderGeneratorFrameHandler)
	mux.HandleFunc("/api/shard-file", shardFileHandler)
	mux.HandleFunc("/api/get-shard", getShardHandler)
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("ok"))
	})
	mux.HandleFunc("/favicon.ico", func(w http.ResponseWriter, r *http.Request) {
		// Browsers aggressively request this. Return 204 No Content to prevent 404s in logs.
		w.WriteHeader(http.StatusNoContent)
	})
	// Serve Strobos at /strobos/
	{
		strobosRoot := "web/strobos"
		fs := http.Dir(strobosRoot)
		// FileServer must be wrapped with StripPrefix for /strobos/
		strobosFS := http.StripPrefix("/strobos/", http.FileServer(fs))
		// Ensure /strobos redirects to /strobos/
		mux.HandleFunc("/strobos", func(w http.ResponseWriter, r *http.Request) {
			http.Redirect(w, r, "/strobos/", http.StatusMovedPermanently)
		})
		mux.HandleFunc("/strobos/", func(w http.ResponseWriter, r *http.Request) {
			noCache(w)
			// Serve file if it exists; otherwise serve strobos index.html as SPA fallback
			p := strings.TrimPrefix(r.URL.Path, "/strobos/")
			if p == "" { // Directory root → index.html
				http.ServeFile(w, r, filepath.Join(strobosRoot, "index.html"))
				return
			}
			full := filepath.Join(strobosRoot, p)
			if _, err := os.Stat(full); os.IsNotExist(err) {
				// SPA fallback to index.html
				http.ServeFile(w, r, filepath.Join(strobosRoot, "index.html"))
				return
			}
			// Serve the actual file from strobosRoot
			strobosFS.ServeHTTP(w, r)
		})
	}

	mux.Handle("/", noCacheMiddleware(http.FileServer(webDir)))
	// (sandbox route removed: main app serves only at root)

	// Scoped SSE live-reload for Strobos under /strobos/__livereload
	{
		type liveSub chan string
		hubAdd := make(chan liveSub)
		hubRm := make(chan liveSub)
		hubBc := make(chan string, 8)
		subs := map[liveSub]struct{}{}
		go func() {
			for {
				select {
				case c := <-hubAdd:
					subs[c] = struct{}{}
				case c := <-hubRm:
					delete(subs, c)
					close(c)
				case m := <-hubBc:
					for c := range subs {
						select {
						case c <- m:
						default:
						}
					}
				}
			}
		}()
		mux.HandleFunc("/strobos/__livereload", func(w http.ResponseWriter, r *http.Request) {
			noCache(w)
			w.Header().Set("Content-Type", "text/event-stream")
			w.Header().Set("Cache-Control", "no-cache")
			w.Header().Set("Connection", "keep-alive")
			flusher, ok := w.(http.Flusher)
			if !ok {
				http.Error(w, "stream unsupported", http.StatusInternalServerError)
				return
			}
			ch := make(liveSub, 4)
			hubAdd <- ch
			defer func() { hubRm <- ch }()
			_, _ = io.WriteString(w, "event: ping\n\n")
			flusher.Flush()
			ticker := time.NewTicker(20 * time.Second)
			defer ticker.Stop()
			for {
				select {
				case <-r.Context().Done():
					return
				case msg := <-ch:
					_, _ = io.WriteString(w, "data: "+msg+"\n\n")
					flusher.Flush()
				case <-ticker.C:
					_, _ = io.WriteString(w, "event: ping\n\n")
					flusher.Flush()
				}
			}
		})
		// Poll strobos dir and broadcast reload
		go func() {
			prev, _ := pollDirModstamp("web/strobos")
			for {
				time.Sleep(500 * time.Millisecond)
				cur, err := pollDirModstamp("web/strobos")
				if err != nil {
					continue
				}
				if cur != prev {
					prev = cur
					select {
					case hubBc <- "reload":
					default:
					}
				}
			}
		}()
	}

	// Server-side processing APIs
	mux.HandleFunc("/api/list-dirs", listDirsHandler)
	mux.HandleFunc("/api/list-files", listFilesHandler)
	mux.HandleFunc("/api/process-frame", processFrameHandler)
	mux.HandleFunc("/api/count-files", countFilesProgressHandler)
	mux.HandleFunc("/api/start-export", startExportHandler)
	mux.HandleFunc("/api/job-status", jobStatusHandler)
	mux.HandleFunc("/api/cancel-job", cancelJobHandler)

	srv := &http.Server{
		Addr:              addr,
		Handler:           logRequest(mux),
		ReadTimeout:       5 * time.Second,
		ReadHeaderTimeout: 5 * time.Second,
		WriteTimeout:      0, // allow long-lived SSE connections
		IdleTimeout:       60 * time.Second,
	}

	go func() {
		log.Printf("octane listening on http://%s:%s/", bind, port)
		if err := srv.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("listen: %v", err)
		}
	}()

	// Graceful shutdown
	quit := make(chan os.Signal, 1)
	signal.Notify(quit, os.Interrupt, syscall.SIGTERM)
	<-quit
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := srv.Shutdown(ctx); err != nil {
		log.Printf("server shutdown: %v", err)
	}
	log.Println("octane stopped")
}

func getenv(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}

func logRequest(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		next.ServeHTTP(w, r)
		log.Printf("%s %s %s %s", r.RemoteAddr, r.Method, r.URL.Path, time.Since(start))
	})
}

func noCache(w http.ResponseWriter) {
	w.Header().Set("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
	w.Header().Set("Pragma", "no-cache")
	w.Header().Set("Expires", "0")
}

func noCacheMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		noCache(w)
		next.ServeHTTP(w, r)
	})
}

// pollDirModstamp returns a coarse fingerprint for a directory tree
func pollDirModstamp(root string) (int64, error) {
	var stamp int64
	err := filepath.Walk(root, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return nil
		}
		if info.IsDir() {
			base := filepath.Base(path)
			if strings.HasPrefix(base, ".") || base == "node_modules" {
				return filepath.SkipDir
			}
			return nil
		}
		low := strings.ToLower(path)
		if !(strings.HasSuffix(low, ".html") || strings.HasSuffix(low, ".css") || strings.HasSuffix(low, ".js") || strings.HasSuffix(low, ".json") || strings.HasSuffix(low, ".md")) {
			return nil
		}
		stamp ^= info.ModTime().UnixNano() ^ info.Size()
		return nil
	})
	return stamp, err
}

// ---- Server-side processing: list dirs/files and process frames ----

func within(root, p string) bool {
	rp := filepath.Clean(p)
	rr := filepath.Clean(root)
	rel, err := filepath.Rel(rr, rp)
	if err != nil {
		return false
	}
	return !strings.HasPrefix(rel, "..")
}

func listDirsHandler(w http.ResponseWriter, r *http.Request) {
	noCache(w)
	root := r.URL.Query().Get("root")
	if root == "" {
		root = "/mnt/raid0"
	}
	entries, err := os.ReadDir(root)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			w.Header().Set("Content-Type", "application/json")
			json.NewEncoder(w).Encode(map[string]any{"root": root, "dirs": []string{}, "stats": []any{}})
			return
		}
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	type DirStat struct {
		Name  string `json:"name"`
		Total int    `json:"total"`
	}
	var dirs []string
	var stats []DirStat
	for _, de := range entries {
		if !de.IsDir() {
			continue
		}
		name := de.Name()
		dirs = append(dirs, name)
		// Shallow count of image files in the subdirectory
		dirPath := filepath.Join(root, name)
		df, err := os.ReadDir(dirPath)
		if err != nil {
			stats = append(stats, DirStat{Name: name, Total: 0})
			continue
		}
		total := 0
		for _, e := range df {
			if e.IsDir() {
				continue
			}
			low := strings.ToLower(e.Name())
			if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
				total++
			}
		}
		stats = append(stats, DirStat{Name: name, Total: total})
	}
	sort.Strings(dirs)
	sort.Slice(stats, func(i, j int) bool { return stats[i].Name < stats[j].Name })
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{"root": root, "dirs": dirs, "stats": stats})
}

func listFilesHandler(w http.ResponseWriter, r *http.Request) {
	noCache(w)
	dir := r.URL.Query().Get("dir")
	if dir == "" {
		http.Error(w, "missing dir", http.StatusBadRequest)
		return
	}
	root := "/mnt/raid0"
	if !within(root, dir) {
		http.Error(w, "dir not allowed", http.StatusForbidden)
		return
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	var names []string
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		name := e.Name()
		low := strings.ToLower(name)
		if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
			names = append(names, name)
		}
	}
	sort.Strings(names)
	total := len(names)
	// Optional page/size
	page, _ := strconv.Atoi(r.URL.Query().Get("page"))
	size, _ := strconv.Atoi(r.URL.Query().Get("size"))
	if page < 0 {
		page = 0
	}
	if size <= 0 {
		size = 0
	}
	var slice []string
	if size > 0 {
		start := page * size
		if start < total {
			end := start + size
			if end > total {
				end = total
			}
			slice = names[start:end]
		} else {
			slice = []string{}
		}
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{"dir": dir, "total": total, "files": slice})
}

// countFilesProgressHandler streams a running count of image files in a dir via SSE
func countFilesProgressHandler(w http.ResponseWriter, r *http.Request) {
	noCache(w)
	dir := r.URL.Query().Get("dir")
	if dir == "" {
		http.Error(w, "missing dir", http.StatusBadRequest)
		return
	}
	root := "/mnt/raid0"
	if !within(root, dir) {
		http.Error(w, "dir not allowed", http.StatusForbidden)
		return
	}

	flusher, ok := w.(http.Flusher)
	if !ok {
		http.Error(w, "stream unsupported", http.StatusInternalServerError)
		return
	}

	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")

	entries, err := os.ReadDir(dir)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	totalMatches := 0
	totalEntries := len(entries)
	// send initial totalEntries hint
	fmt.Fprintf(w, "data: {\"count\":0,\"totalEntries\":%d}\n\n", totalEntries)
	flusher.Flush()
	// iterate and stream progress
	for i, e := range entries {
		if !e.IsDir() {
			low := strings.ToLower(e.Name())
			if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
				totalMatches++
			}
		}
		// Throttle events: every 100 entries or at end
		if i%100 == 0 || i == totalEntries-1 {
			fmt.Fprintf(w, "data: {\"count\":%d,\"totalEntries\":%d}\n\n", totalMatches, totalEntries)
			flusher.Flush()
		}
	}
	// final done marker with total matches
	fmt.Fprintf(w, "data: {\"done\":true,\"total\":%d}\n\n", totalMatches)
	flusher.Flush()
}

type ProcessFrameRequest struct {
	Dir     string                `json:"dir"`
	Index   int                   `json:"index"`
	Prefix  string                `json:"prefix"`
	Pad     int                   `json:"pad"`
	Width   int                   `json:"width"`
	Height  int                   `json:"height"`
	Levels  *exporter.LevelsConf  `json:"levels"`
	Mosaic  *exporter.MosaicConf  `json:"mosaic"`
	Poster  *exporter.PosterConf  `json:"posterize"`
	Palette *exporter.PaletteConf `json:"palette"`
}

func processFrameHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	var req ProcessFrameRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	root := "/mnt/raid0"
	if !within(root, req.Dir) {
		http.Error(w, "dir not allowed", http.StatusForbidden)
		return
	}
	// Try prefix/pad direct filename if provided
	path := ""
	if req.Prefix != "" {
		pad := req.Pad
		// Build candidate filenames with and without zero-padding
		np := fmt.Sprintf("%d", req.Index)
		var candidates []string
		if pad > 0 {
			zp := fmt.Sprintf("%0*d", pad, req.Index)
			candidates = append(candidates,
				filepath.Join(req.Dir, req.Prefix+zp+".png"),
				filepath.Join(req.Dir, req.Prefix+zp+".jpg"),
				filepath.Join(req.Dir, req.Prefix+zp+".jpeg"),
			)
		}
		candidates = append(candidates,
			filepath.Join(req.Dir, req.Prefix+np+".png"),
			filepath.Join(req.Dir, req.Prefix+np+".jpg"),
			filepath.Join(req.Dir, req.Prefix+np+".jpeg"),
		)
		for _, c := range candidates {
			if _, err := os.Stat(c); err == nil {
				path = c
				break
			}
		}
	}
	if path == "" {
		names, err := listImageNames(req.Dir)
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadRequest)
			return
		}
		if len(names) == 0 {
			http.Error(w, "no image files", http.StatusBadRequest)
			return
		}
		idx := req.Index
		if idx < 0 {
			idx = 0
		}
		if idx >= len(names) {
			idx = len(names) - 1
		}
		path = filepath.Join(req.Dir, names[idx])
	}

	f, err := os.Open(path)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	defer f.Close()
	img, _, err := image.Decode(f)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}

	// Optional scale to target size with nearest neighbor
	dst := exporter.ToRGBA(img)
	tw, th := req.Width, req.Height
	if tw > 0 && th > 0 && (tw != dst.Bounds().Dx() || th != dst.Bounds().Dy()) {
		dst = exporter.ScaleNearest(dst, tw, th)
	}

	// Levels / grayscale / invert
	if req.Levels != nil {
		exporter.ApplyLevels(dst, req.Levels)
	}
	// Mosaic
	if req.Mosaic != nil && req.Mosaic.Enabled {
		dst = exporter.MosaicImage(dst, exporter.Max1(req.Mosaic.BlockW), exporter.Max1(req.Mosaic.BlockH))
	}
	// Posterize
	if req.Poster != nil && req.Poster.Enabled {
		exporter.PosterizeImage(dst, req.Poster.Levels)
	}
	// Palette map
	if req.Palette != nil && req.Palette.Enabled && len(req.Palette.Colors) > 0 {
		pals := exporter.ColorsFromInts(req.Palette.Colors)
		exporter.PaletteMapImage(dst, pals, req.Palette.UseLab)
	}

	w.Header().Set("Content-Type", "image/png")
	_ = exporter.PngEncode(w, dst)
}

func listImageNames(dir string) ([]string, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	var names []string
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		low := strings.ToLower(e.Name())
		if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
			names = append(names, e.Name())
		}
	}
	sort.Strings(names)
	return names, nil
}

type PngSaveRequest struct {
	Data     string `json:"data"`
	Filename string `json:"filename"`
	Subdir   string `json:"subdir"`
	Path     string `json:"path"`
}

func savePngHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "Only POST method is allowed", http.StatusMethodNotAllowed)
		return
	}

	var req PngSaveRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}

	// Read save path from env; align default with UI
	basePath := getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
	if strings.TrimSpace(req.Path) != "" {
		if isSecurePath(basePath, req.Path) {
			basePath = req.Path
		}
	}
	saveDir := filepath.Join(basePath, req.Subdir)
	if err := os.MkdirAll(saveDir, 0755); err != nil {
		http.Error(w, "Failed to create directory: "+err.Error(), http.StatusInternalServerError)
		return
	}

	// Decode the base64 data
	b64data := req.Data[strings.IndexByte(req.Data, ',')+1:]
	pngData, err := base64.StdEncoding.DecodeString(b64data)
	if err != nil {
		http.Error(w, "Failed to decode base64 data: "+err.Error(), http.StatusBadRequest)
		return
	}

	// Save the file
	filePath := filepath.Join(saveDir, req.Filename)
	if err := os.WriteFile(filePath, pngData, 0644); err != nil {
		http.Error(w, "Failed to save file: "+err.Error(), http.StatusInternalServerError)
		return
	}

	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("OK"))
}

type SaveBaseResponse struct {
	BasePath string `json:"basePath"`
}

func saveBaseHandler(w http.ResponseWriter, r *http.Request) {
	noCache(w)
	w.Header().Set("Content-Type", "application/json")
	basePath := getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
	json.NewEncoder(w).Encode(SaveBaseResponse{BasePath: basePath})
}

const (
	SHARD_SIZE = 1 * 1024 * 1024 // 1MB
	SHARD_DIR  = "/tmp/octane_shards"
)

type ShardResponse struct {
	SessionID  string `json:"sessionID"`
	TotalSize  int64  `json:"totalSize"`
	ShardCount int    `json:"shardCount"`
	ShardSize  int    `json:"shardSize"`
}

func shardFileHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "Only POST method is allowed", http.StatusMethodNotAllowed)
		return
	}

	if err := r.ParseMultipartForm(32 << 20); err != nil { // 32MB max memory
		http.Error(w, "Failed to parse multipart form: "+err.Error(), http.StatusBadRequest)
		return
	}

	file, _, err := r.FormFile("file")
	if err != nil {
		http.Error(w, "Failed to get file from form: "+err.Error(), http.StatusBadRequest)
		return
	}
	defer file.Close()

	sessionID := newSessionID()
	sessionDir := filepath.Join(SHARD_DIR, sessionID)
	if err := os.MkdirAll(sessionDir, 0755); err != nil {
		http.Error(w, "Failed to create session directory: "+err.Error(), http.StatusInternalServerError)
		return
	}

	shardIndex := 0
	totalSize := int64(0)
	buffer := make([]byte, SHARD_SIZE)
	for {
		bytesRead, err := file.Read(buffer)
		if err != nil && err != io.EOF {
			http.Error(w, "Failed to read file: "+err.Error(), http.StatusInternalServerError)
			return
		}
		if bytesRead == 0 {
			break
		}

		totalSize += int64(bytesRead)
		shardPath := filepath.Join(sessionDir, fmt.Sprintf("shard_%d.txt", shardIndex))
		if err := os.WriteFile(shardPath, buffer[:bytesRead], 0644); err != nil {
			http.Error(w, "Failed to write shard: "+err.Error(), http.StatusInternalServerError)
			return
		}
		shardIndex++
	}

	response := ShardResponse{
		SessionID:  sessionID,
		TotalSize:  totalSize,
		ShardCount: shardIndex,
		ShardSize:  SHARD_SIZE,
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(response)
}

func getShardHandler(w http.ResponseWriter, r *http.Request) {
	sessionID := r.URL.Query().Get("id")
	shard := r.URL.Query().Get("shard")

	// Security: Sanitize inputs to prevent path traversal.
	// A valid UUID won't contain path separators, but this is a good defense-in-depth measure.
	if strings.Contains(sessionID, ".") || strings.Contains(sessionID, "/") {
		http.Error(w, "Invalid session ID", http.StatusBadRequest)
		return
	}
	// Ensure the shard is a simple integer.
	if _, err := strconv.Atoi(shard); err != nil {
		http.Error(w, "Invalid shard index", http.StatusBadRequest)
		return
	}

	shardPath := filepath.Join(SHARD_DIR, sessionID, fmt.Sprintf("shard_%s.txt", shard))
	http.ServeFile(w, r, shardPath)
}

// --- Export: unified save-file endpoint used by the UI ---
// Accepts JSON payloads for both PNG frames (data URL) and JSON settings snapshots.
type SaveFileRequest struct {
	Filename string `json:"filename"`
	Subdir   string `json:"subdir"`
	DataType string `json:"dataType"` // "png" or "json"
	Data     string `json:"data"`     // data URL for PNG or raw JSON string
	Path     string `json:"path"`
}

func saveFileHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "Only POST method is allowed", http.StatusMethodNotAllowed)
		return
	}

	contentType := r.Header.Get("Content-Type")
	if !strings.HasPrefix(contentType, "application/json") {
		http.Error(w, "Unsupported Content-Type", http.StatusUnsupportedMediaType)
		return
	}

	var payload SaveFileRequest
	if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
		http.Error(w, "Failed to decode payload: "+err.Error(), http.StatusBadRequest)
		return
	}

	var bytes []byte
	if strings.HasPrefix(payload.Data, "data:image/png") {
		// Extract the base64 part from data URL
		idx := strings.IndexByte(payload.Data, ',')
		if idx < 0 {
			http.Error(w, "Invalid data URL", http.StatusBadRequest)
			return
		}
		decoded, err := base64.StdEncoding.DecodeString(payload.Data[idx+1:])
		if err != nil {
			http.Error(w, "Failed to decode base64 data: "+err.Error(), http.StatusBadRequest)
			return
		}
		bytes = decoded
	} else {
		// Treat as raw text/JSON bytes
		bytes = []byte(payload.Data)
	}

	if err := writeExportFile(payload.Path, payload.Subdir, payload.Filename, bytes); err != nil {
		http.Error(w, err.Error(), http.StatusInternalServerError)
		return
	}

	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("OK"))
}

func zipDirHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var payload struct {
		Subdir string `json:"subdir"`
		Path   string `json:"path"`
	}
	if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
		http.Error(w, "bad json", http.StatusBadRequest)
		return
	}
	basePath := getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
	if trim := strings.TrimSpace(payload.Path); trim != "" && isSecurePath(basePath, trim) {
		basePath = trim
	}
	dir := filepath.Join(basePath, payload.Subdir)
	if !isSecurePath(basePath, dir) {
		http.Error(w, "invalid path", http.StatusBadRequest)
		return
	}
	info, err := os.Stat(dir)
	if err != nil {
		if os.IsNotExist(err) {
			http.Error(w, "dir not found", http.StatusNotFound)
		} else {
			http.Error(w, err.Error(), http.StatusBadRequest)
		}
		return
	}
	if !info.IsDir() {
		http.Error(w, "not a directory", http.StatusBadRequest)
		return
	}
	leaf := filepath.Base(dir)
	w.Header().Set("Content-Type", "application/zip")
	w.Header().Set("Content-Disposition", fmt.Sprintf("attachment; filename=%s.zip", leaf))
	zw := zip.NewWriter(w)
	defer zw.Close()
	if err := filepath.Walk(dir, func(path string, info os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		if info.IsDir() {
			return nil
		}
		rel, err := filepath.Rel(dir, path)
		if err != nil {
			return err
		}
		fh, err := os.Open(path)
		if err != nil {
			return err
		}
		defer fh.Close()
		f, err := zw.Create(filepath.ToSlash(rel))
		if err != nil {
			return err
		}
		_, err = io.Copy(f, fh)
		return err
	}); err != nil {
		log.Printf("zip-dir %q: %v", dir, err)
	}
}

// Securely write a file within the configured export directory.
func writeExportFile(base, subdir, filename string, data []byte) error {
	basePath := base
	if basePath == "" {
		basePath = getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
	}
	saveDir := filepath.Join(basePath, subdir)
	if !isSecurePath(basePath, saveDir) {
		return &os.PathError{Op: "write", Path: saveDir, Err: os.ErrPermission}
	}
	if err := os.MkdirAll(saveDir, 0755); err != nil {
		return err
	}
	filePath := filepath.Join(saveDir, filename)
	if !isSecurePath(saveDir, filePath) {
		return &os.PathError{Op: "write", Path: filePath, Err: os.ErrPermission}
	}
	return os.WriteFile(filePath, data, 0644)
}

func ensureUniqueNumberedSubdir(basePath, subdir string) (string, error) {
	base := strings.TrimSpace(basePath)
	if base == "" {
		base = getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
	}
	clean := strings.TrimSpace(subdir)
	if clean == "" {
		return "", nil
	}
	clean = strings.ReplaceAll(clean, "\\", "/")
	clean = path.Clean(clean)
	clean = strings.TrimPrefix(clean, "./")
	clean = strings.TrimPrefix(clean, "/")
	if clean == "." || clean == "" {
		return "", nil
	}
	if strings.Contains(clean, "..") {
		return "", fmt.Errorf("invalid subdir")
	}
	targetDisk := filepath.Join(base, filepath.FromSlash(clean))
	if !isSecurePath(base, targetDisk) {
		return "", fmt.Errorf("subdir outside base path")
	}
	dirPart := path.Dir(clean)
	if dirPart == "." {
		dirPart = ""
	}
	leaf := path.Base(clean)
	match := numberedSubdirRegex.FindStringSubmatch(leaf)
	if match == nil {
		return clean, nil
	}
	prefix := match[1]
	width := len(match[2])
	startN, err := strconv.Atoi(match[2])
	if err != nil || startN <= 0 {
		startN = 1
	}
	maxExisting := startN - 1
	if maxExisting < 0 {
		maxExisting = 0
	}
	parentDisk := filepath.Join(base, filepath.FromSlash(dirPart))
	if !isSecurePath(base, parentDisk) {
		return "", fmt.Errorf("subdir outside base path")
	}
	entries, err := os.ReadDir(parentDisk)
	if err != nil {
		if os.IsNotExist(err) {
			next := startN
			formatted := fmt.Sprintf("%s%0*d", prefix, width, next)
			if dirPart != "" {
				return path.Join(dirPart, formatted), nil
			}
			return formatted, nil
		}
		return "", err
	}
	for _, entry := range entries {
		if !entry.IsDir() {
			continue
		}
		name := entry.Name()
		m := numberedSubdirRegex.FindStringSubmatch(name)
		if m == nil {
			continue
		}
		if !strings.EqualFold(m[1], prefix) {
			continue
		}
		n, err := strconv.Atoi(m[2])
		if err != nil {
			continue
		}
		if n > maxExisting {
			maxExisting = n
		}
	}
	next := maxExisting + 1
	formatted := fmt.Sprintf("%s%0*d", prefix, width, next)
	if dirPart != "" {
		return path.Join(dirPart, formatted), nil
	}
	return formatted, nil
}

// Ensure target is within base path to prevent traversal
func isSecurePath(base, target string) bool {
	absBase, err := filepath.Abs(base)
	if err != nil {
		return false
	}
	absTarget, err := filepath.Abs(target)
	if err != nil {
		return false
	}
	return strings.HasPrefix(absTarget, absBase)
}

// newSessionID returns a random 32-hex-character string.
func newSessionID() string {
	var b [16]byte
	if _, err := rand.Read(b[:]); err != nil {
		// Fallback to time-based hex if RNG fails (very unlikely)
		return fmt.Sprintf("%x", time.Now().UnixNano())
	}
	return hex.EncodeToString(b[:])
}

func renderGlyphFrameHandler(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "POST only", http.StatusMethodNotAllowed)
		return
	}
	var req exporter.GlyphRenderRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid payload: "+err.Error(), http.StatusBadRequest)
		return
	}
	img, err := exporter.RenderGlyphFrame(&req)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadRequest)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	if err := png.Encode(w, img); err != nil {
		log.Printf("renderGlyphFrame encode: %v", err)
	}
}

type generatorFrameRequest struct {
	Frame  int             `json:"frame"`
	Master exporter.Master `json:"master"`
	Gen    struct {
		Name   string          `json:"name"`
		Params json.RawMessage `json:"params"`
	} `json:"gen"`
}

func renderGeneratorFrameHandler(w http.ResponseWriter, r *http.Request) {
	http.Error(w, "not implemented", http.StatusNotImplemented)
	// if r.Method != http.MethodPost {
	// 	http.Error(w, "POST only", http.StatusMethodNotAllowed)
	// 	return
	// }
	// var req generatorFrameRequest
	// if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
	// 	http.Error(w, "invalid payload: "+err.Error(), http.StatusBadRequest)
	// 	return
	// }
	// factory, ok := generatorRegistry[req.Gen.Name]
	// if !ok {
	// 	http.Error(w, "unknown generator", http.StatusBadRequest)
	// 	return
	// }
	// if req.Master.FontsManifestPath == "" {
	// 	req.Master.FontsManifestPath = filepath.Join("web", "fonts", "fonts.json")
	// }
	// gen := factory()
	// if err := gen.Init(req.Master, req.Gen.Params); err != nil {
	// 	http.Error(w, err.Error(), http.StatusBadRequest)
	// 	return
	// }
	// img, err := gen.Render(req.Frame)
	// if err != nil {
	// 	http.Error(w, err.Error(), http.StatusInternalServerError)
	// 	return
	// }
	// w.Header().Set("Content-Type", "image/png")
	// if err := png.Encode(w, img); err != nil {
	// 	log.Printf("renderGeneratorFrame encode: %v", err)
	// }
}
