package main

import (
    "bytes"
    "archive/zip"
    "context"
    "fmt"
    "io"
    "log"
    "mime"
    "net/http"
    "os"
    "os/signal"
    "path/filepath"
    "strings"
    "syscall"

    "encoding/json"
    "image"
    "image/color"
    "image/draw"
    _ "image/jpeg"
    "image/png"
    "math"
    "sort"
    "strconv"
    "time"
)

// --- Simple server-sent-events live reload (dev convenience) ---
type liveHub struct {
    subs     map[chan string]struct{}
    addCh    chan chan string
    rmCh     chan chan string
    broadcast chan string
}

func newLiveHub() *liveHub {
    h := &liveHub{
        subs: make(map[chan string]struct{}),
        addCh: make(chan chan string),
        rmCh: make(chan chan string),
        broadcast: make(chan string, 8),
    }
    go func() {
        for {
            select {
            case c := <-h.addCh:
                h.subs[c] = struct{}{}
            case c := <-h.rmCh:
                delete(h.subs, c)
                close(c)
            case msg := <-h.broadcast:
                for c := range h.subs {
                    select { case c <- msg: default: }
                }
            }
        }
    }()
    return h
}

func (h *liveHub) send(msg string) { select { case h.broadcast <- msg: default: } }

// pollDirModstamp returns a coarse fingerprint for a directory tree
func pollDirModstamp(root string) (int64, error) {
    var stamp int64
    err := filepath.Walk(root, func(path string, info os.FileInfo, err error) error {
        if err != nil { return nil }
        if info.IsDir() {
            base := filepath.Base(path)
            if strings.HasPrefix(base, ".") || base == "node_modules" { return filepath.SkipDir }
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

func main() {
	port := getenv("PORT", "61234")
	bind := getenv("BIND_ADDR", "0.0.0.0")
	addr := bind + ":" + port

	mux := http.NewServeMux() // Use standard HTTP mux for predictable routing

	// Extra MIME types for fonts
	_ = mime.AddExtensionType(".ttf", "font/ttf")
	_ = mime.AddExtensionType(".otf", "font/otf")
	_ = mime.AddExtensionType(".woff", "font/woff")
	_ = mime.AddExtensionType(".woff2", "font/woff2")

	// --- API Routes (NO middleware that could interfere) ---
	mux.HandleFunc("/api/save-file", func(w http.ResponseWriter, r *http.Request) {
		noCache(w) // Apply no-cache headers directly
		saveFileHandler(w, r)
	})
    mux.HandleFunc("/api/zip-dir", zipDirHandler)
    mux.HandleFunc("/api/batch-export", batchExportHandler)
	// Server-side directory listing + processing (mirrors root server)
	mux.HandleFunc("/api/list-dirs", listDirsHandler)
	mux.HandleFunc("/api/list-files", listFilesHandler)
	mux.HandleFunc("/api/process-frame", processFrameHandler)
	mux.HandleFunc("/api/count-files", countFilesProgressHandler)
	mux.HandleFunc("/api/zip-dir", zipDirHandler)

	// --- System Routes ---
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte("ok"))
	})
	mux.HandleFunc("/favicon.ico", func(w http.ResponseWriter, r *http.Request) {
		// Browsers aggressively request this. Return 204 No Content to prevent 404s in logs.
		w.WriteHeader(http.StatusNoContent)
	})

    // --- Static File Server with SPA support ---
    // Strobos route: serve from web/strobos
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

    // This handler serves static files from the "web" directory.
    // Any request that doesn't match a file will serve index.html instead.
    fileServer := http.FileServer(http.Dir("web"))
	mux.HandleFunc("/", func(w http.ResponseWriter, r *http.Request) {
		// Defensively reject any /api/ calls that might slip through.
		if strings.HasPrefix(r.URL.Path, "/api/") {
			http.NotFound(w, r)
			return
		}
		noCache(w)
		// Check if the requested file exists. If not, serve index.html.
		if _, err := os.Stat(filepath.Join("web", r.URL.Path)); os.IsNotExist(err) {
			http.ServeFile(w, r, "web/index.html")
			return
		}
		fileServer.ServeHTTP(w, r)
	})

    // Live-reload endpoint (SSE). Enabled unless LIVE_RELOAD=0
    lrEnabled := getenv("LIVE_RELOAD", "1") != "0"
    var hub *liveHub
    if lrEnabled {
        hub = newLiveHub()
        // Scoped path for Strobos under /strobos/__livereload
        mux.HandleFunc("/strobos/__livereload", func(w http.ResponseWriter, r *http.Request) {
            noCache(w)
            w.Header().Set("Content-Type", "text/event-stream")
            w.Header().Set("Cache-Control", "no-cache, no-transform")
            w.Header().Set("Connection", "keep-alive")
            w.Header().Set("X-Accel-Buffering", "no") // nginx: disable buffering for SSE
            flusher, ok := w.(http.Flusher)
            if !ok { http.Error(w, "stream unsupported", http.StatusInternalServerError); return }
            ch := make(chan string, 4)
            hub.addCh <- ch
            defer func(){ hub.rmCh <- ch }()
            _, _ = w.Write([]byte("event: ping\n\n"))
            flusher.Flush()
            notify := r.Context().Done()
            ticker := time.NewTicker(5 * time.Second)
            defer ticker.Stop()
            for {
                select {
                case <-notify:
                    return
                case msg := <-ch:
                    _, _ = w.Write([]byte("data: "+msg+"\n\n"))
                    flusher.Flush()
                case <-ticker.C:
                    _, _ = w.Write([]byte("event: ping\n\n"))
                    flusher.Flush()
                }
            }
        })
        // Poll the web/strobos directory and notify changes
        go func() {
            prev, _ := pollDirModstamp("web/strobos")
            for {
                time.Sleep(500 * time.Millisecond)
                cur, err := pollDirModstamp("web/strobos")
                if err != nil { continue }
                if cur != prev {
                    prev = cur
                    hub.send("reload")
                }
            }
        }()
    }

    srv := &http.Server{
        Addr:              addr,
        Handler:           logRequest(mux),
        ReadTimeout:       5 * time.Second,
        ReadHeaderTimeout: 5 * time.Second,
        WriteTimeout:      0, // no write timeout to support long-lived SSE
        IdleTimeout:       60 * time.Second,
    }

	go func() {
        if lrEnabled {
            log.Printf("octane (strobos) listening on http://%s:%s/ (live reload on)", bind, port)
        } else {
            log.Printf("octane (strobos) listening on http://%s:%s/", bind, port)
        }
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

// statusRecorder is a wrapper for http.ResponseWriter that captures the status code
type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (r *statusRecorder) WriteHeader(status int) {
	r.status = status
	r.ResponseWriter.WriteHeader(status)
}

func logRequest(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		recorder := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
		next.ServeHTTP(recorder, r)
		log.Printf(`%s - "%s %s" %d %s`, r.RemoteAddr, r.Method, r.URL.Path, recorder.status, time.Since(start))
	})
}

func noCache(w http.ResponseWriter) {
	w.Header().Set("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
	w.Header().Set("Pragma", "no-cache")
	w.Header().Set("Expires", "0")
}

type SaveFileRequest struct {
	Filename string          `json:"filename"`
	Subdir   string          `json:"subdir"`
	DataType string          `json:"dataType"` // "png" or "json"
	Data     json.RawMessage `json:"data"`
	Path     string          `json:"path"`
}

func saveFileHandler(w http.ResponseWriter, r *http.Request) {
	contentType := r.Header.Get("Content-Type")

	if strings.HasPrefix(contentType, "multipart/form-data") {
		// This branch handles the PNG image blobs from the web workers.
		if err := r.ParseMultipartForm(10 << 20); err != nil { // 10MB max memory
			http.Error(w, "Failed to parse multipart form: "+err.Error(), http.StatusBadRequest)
			return
		}
		file, _, err := r.FormFile("file")
		if err != nil {
			http.Error(w, "Failed to get 'file' from form data: "+err.Error(), http.StatusBadRequest)
			return
		}
		defer file.Close()

		fileBytes, err := io.ReadAll(file)
		if err != nil {
			http.Error(w, "Failed to read uploaded file data: "+err.Error(), http.StatusInternalServerError)
			return
		}

		subdir := r.FormValue("subdir")
		filename := r.FormValue("filename")
		path := r.FormValue("path")

		if err = writeExportFile(path, subdir, filename, fileBytes); err != nil {
			http.Error(w, err.Error(), http.StatusInternalServerError)
			return
		}
	} else if strings.HasPrefix(contentType, "application/json") {
		// This branch handles the initial JSON settings file.
		// We read the raw body and pass it directly to the file writer,
		// avoiding complex decoding on the server.
		var payload struct {
			Filename string `json:"filename"`
			Subdir   string `json:"subdir"`
			Data     string `json:"data"` // Expect data as a simple string
			Path     string `json:"path"`
		}
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			http.Error(w, "Failed to decode settings payload: "+err.Error(), http.StatusBadRequest)
			return
		}

        if err := writeExportFile(payload.Path, payload.Subdir, payload.Filename, []byte(payload.Data)); err != nil {
			http.Error(w, err.Error(), http.StatusInternalServerError)
			return
		}
	} else {
		http.Error(w, "Unsupported Content-Type", http.StatusUnsupportedMediaType)
		return
	}

	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte("OK"))
}

// isSecurePath checks if the target path is safely within the base path.
// It prevents path traversal attacks (e.g., using "../").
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

// --- Batch export with worker pool (Strobos server) ---
type BatchExportRequest struct {
    Path    string       `json:"path"`
    Dir     string       `json:"dir"`
    Prefix  string       `json:"prefix"`
    Pad     int          `json:"pad"`
    Width   int          `json:"width"`
    Height  int          `json:"height"`
    Range   struct { From int `json:"from"`; To int `json:"to"` } `json:"range"`
    Out     struct { Subdir string `json:"subdir"`; Prefix string `json:"prefix"`; Pad int `json:"pad"` } `json:"out"`
    Levels  *LevelsConf  `json:"levels"`
    Mosaic  *MosaicConf  `json:"mosaic"`
    Poster  *PosterConf  `json:"posterize"`
    Palette *PaletteConf `json:"palette"`
    Workers int          `json:"workers"`
    Settings any         `json:"settings"`
}

type BatchExportResponse struct { Saved int `json:"saved"`; Subdir string `json:"subdir"` }

func batchExportHandler(w http.ResponseWriter, r *http.Request) {
    noCache(w)
    if r.Method != http.MethodPost { http.Error(w, "POST only", http.StatusMethodNotAllowed); return }
    var req BatchExportRequest
    if err := json.NewDecoder(r.Body).Decode(&req); err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
    root := "/mnt/raid0"
    if !within(root, req.Dir) { http.Error(w, "dir not allowed", http.StatusForbidden); return }
    from, to := req.Range.From, req.Range.To
    if to < from { from, to = to, from }
    total := to - from + 1
    if total <= 0 { http.Error(w, "empty range", http.StatusBadRequest); return }
    if req.Settings != nil {
        if b, err := json.MarshalIndent(req.Settings, "", "  "); err == nil { _ = writeExportFile(req.Path, req.Out.Subdir, "settings.json", b) }
    }
    type job struct{ idx int }
    jobs := make(chan job, total)
    type res struct{ ok bool }
    results := make(chan res, total)
    workers := req.Workers; if workers <= 0 { workers = 15 }; if workers > 256 { workers = 256 }
    worker := func(){ for j := range jobs { if err := processAndSaveOne(req, j.idx); err != nil { results <- res{false} } else { results <- res{true} } } }
    for i:=0; i<workers; i++ { go worker() }
    for i:=from; i<=to; i++ { jobs <- job{idx:i} }
    close(jobs)
    saved := 0
    for i:=0; i<total; i++ { if (<-results).ok { saved++ } }
    w.Header().Set("Content-Type", "application/json")
    _ = json.NewEncoder(w).Encode(BatchExportResponse{ Saved: saved, Subdir: req.Out.Subdir })
}

func processAndSaveOne(cfg BatchExportRequest, index int) error {
    path := ""
    if cfg.Prefix != "" {
        np := fmt.Sprintf("%d", index)
        var candidates []string
        if cfg.Pad > 0 {
            zp := fmt.Sprintf("%0*d", cfg.Pad, index)
            candidates = append(candidates,
                filepath.Join(cfg.Dir, cfg.Prefix+zp+".png"),
                filepath.Join(cfg.Dir, cfg.Prefix+zp+".jpg"),
                filepath.Join(cfg.Dir, cfg.Prefix+zp+".jpeg"),
            )
        }
        candidates = append(candidates,
            filepath.Join(cfg.Dir, cfg.Prefix+np+".png"),
            filepath.Join(cfg.Dir, cfg.Prefix+np+".jpg"),
            filepath.Join(cfg.Dir, cfg.Prefix+np+".jpeg"),
        )
        for _, c := range candidates { if _, err := os.Stat(c); err == nil { path = c; break } }
    }
    if path == "" {
        names, err := listImageNames(cfg.Dir); if err != nil { return err }
        if len(names) == 0 { return fmt.Errorf("no image files") }
        idx := index; if idx < 0 { idx = 0 }; if idx >= len(names) { idx = len(names)-1 }
        path = filepath.Join(cfg.Dir, names[idx])
    }
    f, err := os.Open(path); if err != nil { return err }; defer f.Close()
    img, _, err := image.Decode(f); if err != nil { return err }
    dst := toRGBA(img)
    tw, th := cfg.Width, cfg.Height
    if tw > 0 && th > 0 && (tw != dst.Bounds().Dx() || th != dst.Bounds().Dy()) { dst = scaleNearest(dst, tw, th) }
    if cfg.Levels != nil { applyLevels(dst, cfg.Levels) }
    if cfg.Mosaic != nil && cfg.Mosaic.Enabled { dst = mosaicImage(dst, max1(cfg.Mosaic.BlockW), max1(cfg.Mosaic.BlockH)) }
    if cfg.Poster != nil && cfg.Poster.Enabled { posterizeImage(dst, cfg.Poster.Levels) }
    if cfg.Palette != nil && cfg.Palette.Enabled && len(cfg.Palette.Colors) > 0 { pals := colorsFromInts(cfg.Palette.Colors); paletteMapImage(dst, pals, cfg.Palette.UseLab) }
    var buf bytes.Buffer
    if err := png.Encode(&buf, dst); err != nil { return err }
    // Build output filename
    var outName string
    if cfg.Out.Pad > 0 { outName = fmt.Sprintf("%s%0*d.png", cfg.Out.Prefix, cfg.Out.Pad, index) } else { outName = fmt.Sprintf("%s%d.png", cfg.Out.Prefix, index) }
    return writeExportFile(cfg.Path, cfg.Out.Subdir, outName, buf.Bytes())
}

// zipDirHandler zips a directory under OCTANE_SAVE_PATH and streams it.
func zipDirHandler(w http.ResponseWriter, r *http.Request) {
    noCache(w)
    if r.Method != http.MethodPost {
        http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
        return
    }
    var payload struct{
        Subdir string `json:"subdir"`
        Path   string `json:"path"`
    }
    if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
        http.Error(w, "bad json", http.StatusBadRequest)
        return
    }
    basePath := getenv("OCTANE_SAVE_PATH", "/mnt/raid0/octane/exports")
    if strings.TrimSpace(payload.Path) != "" {
        // Trust client path only if it's within basePath; otherwise ignore
        if isSecurePath(basePath, payload.Path) {
            basePath = payload.Path
        }
    }
    dir := filepath.Join(basePath, payload.Subdir)
    if !isSecurePath(basePath, dir) {
        http.Error(w, "invalid path", http.StatusBadRequest)
        return
    }
    if _, err := os.Stat(dir); err != nil {
        http.Error(w, "dir not found", http.StatusNotFound)
        return
    }
    leaf := filepath.Base(dir)
    w.Header().Set("Content-Type", "application/zip")
    w.Header().Set("Content-Disposition", fmt.Sprintf("attachment; filename=%s.zip", leaf))
    zw := zip.NewWriter(w)
    defer zw.Close()
    err := filepath.Walk(dir, func(path string, info os.FileInfo, err error) error {
        if err != nil { return err }
        if info.IsDir() { return nil }
        rel, err := filepath.Rel(dir, path)
        if err != nil { return err }
        fh, err := os.Open(path)
        if err != nil { return err }
        defer fh.Close()
        f, err := zw.Create(filepath.ToSlash(rel))
        if err != nil { return err }
        _, err = io.Copy(f, fh)
        return err
    })
    if err != nil {
        // zip write errors might have already sent partial output; best effort
        log.Printf("zip error: %v", err)
    }
}

// ---------------- Server-side processing helpers (duplicated for module server) ----------------

func within(root, p string) bool {
    rp := filepath.Clean(p)
    rr := filepath.Clean(root)
    rel, err := filepath.Rel(rr, rp)
    if err != nil { return false }
    return !strings.HasPrefix(rel, "..")
}

func listDirsHandler(w http.ResponseWriter, r *http.Request) {
    noCache(w)
    root := r.URL.Query().Get("root")
    if root == "" { root = "/mnt/raid0" }
    entries, err := os.ReadDir(root)
    if err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
    type DirStat struct { Name string `json:"name"`; Total int `json:"total"` }
    var dirs []string
    var stats []DirStat
    for _, de := range entries {
        if !de.IsDir() { continue }
        name := de.Name()
        dirs = append(dirs, name)
        // Shallow count of image files in the subdirectory
        dirPath := filepath.Join(root, name)
        df, err := os.ReadDir(dirPath)
        if err != nil { stats = append(stats, DirStat{Name: name, Total: 0}); continue }
        total := 0
        for _, e := range df {
            if e.IsDir() { continue }
            low := strings.ToLower(e.Name())
            if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
                total++
            }
        }
        stats = append(stats, DirStat{Name: name, Total: total})
    }
    sort.Strings(dirs)
    // keep stats order aligned to dirs order for simplicity
    sort.Slice(stats, func(i, j int) bool { return stats[i].Name < stats[j].Name })
    w.Header().Set("Content-Type", "application/json")
    _ = json.NewEncoder(w).Encode(map[string]any{"root": root, "dirs": dirs, "stats": stats})
}

func listFilesHandler(w http.ResponseWriter, r *http.Request) {
    noCache(w)
    dir := r.URL.Query().Get("dir")
    if dir == "" { http.Error(w, "missing dir", http.StatusBadRequest); return }
    root := "/mnt/raid0"
    if !within(root, dir) { http.Error(w, "dir not allowed", http.StatusForbidden); return }
    entries, err := os.ReadDir(dir)
    if err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
    var names []string
    for _, e := range entries {
        if e.IsDir() { continue }
        low := strings.ToLower(e.Name())
        if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
            names = append(names, e.Name())
        }
    }
    sort.Strings(names)
    total := len(names)
    w.Header().Set("Content-Type", "application/json")
    _ = json.NewEncoder(w).Encode(map[string]any{"dir": dir, "total": total, "files": []string{}})
}

// countFilesProgressHandler streams a running count of image files in a dir via SSE
func countFilesProgressHandler(w http.ResponseWriter, r *http.Request) {
    noCache(w)
    dir := r.URL.Query().Get("dir")
    if dir == "" { http.Error(w, "missing dir", http.StatusBadRequest); return }
    root := "/mnt/raid0"
    if !within(root, dir) { http.Error(w, "dir not allowed", http.StatusForbidden); return }

    flusher, ok := w.(http.Flusher)
    if !ok { http.Error(w, "stream unsupported", http.StatusInternalServerError); return }

    w.Header().Set("Content-Type", "text/event-stream")
    w.Header().Set("Cache-Control", "no-cache")
    w.Header().Set("Connection", "keep-alive")

    entries, err := os.ReadDir(dir)
    if err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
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
    Dir      string        `json:"dir"`
    Index    int           `json:"index"`
    Prefix   string        `json:"prefix"`
    Pad      int           `json:"pad"`
    Width    int           `json:"width"`
    Height   int           `json:"height"`
    Levels   *LevelsConf   `json:"levels"`
    Mosaic   *MosaicConf   `json:"mosaic"`
    Poster   *PosterConf   `json:"posterize"`
    Palette  *PaletteConf  `json:"palette"`
}
type LevelsConf struct { DoGray bool `json:"doGray"`; Black int `json:"black"`; White int `json:"white"`; Gamma float64 `json:"gamma"`; Invert bool `json:"invert"` }
type MosaicConf struct { Enabled bool `json:"enabled"`; BlockW int `json:"blockW"`; BlockH int `json:"blockH"` }
type PosterConf struct { Enabled bool `json:"enabled"`; Levels int `json:"levels"` }
type PaletteConf struct { Enabled bool `json:"enabled"`; UseLab bool `json:"useLab"`; Colors [][]int `json:"colors"` }

func processFrameHandler(w http.ResponseWriter, r *http.Request) {
    if r.Method != http.MethodPost { http.Error(w, "POST only", http.StatusMethodNotAllowed); return }
    var req ProcessFrameRequest
    if err := json.NewDecoder(r.Body).Decode(&req); err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
    root := "/mnt/raid0"
    if !within(root, req.Dir) { http.Error(w, "dir not allowed", http.StatusForbidden); return }
    path := ""
    if req.Prefix != "" {
        np := strconv.Itoa(req.Index)
        if req.Pad > 0 {
            zp := fmt.Sprintf("%0*d", req.Pad, req.Index)
            cands := []string{ filepath.Join(req.Dir, req.Prefix+zp+".png"), filepath.Join(req.Dir, req.Prefix+zp+".jpg"), filepath.Join(req.Dir, req.Prefix+zp+".jpeg") }
            for _, c := range cands { if _, err := os.Stat(c); err == nil { path = c; break } }
        }
        if path == "" {
            cands := []string{ filepath.Join(req.Dir, req.Prefix+np+".png"), filepath.Join(req.Dir, req.Prefix+np+".jpg"), filepath.Join(req.Dir, req.Prefix+np+".jpeg") }
            for _, c := range cands { if _, err := os.Stat(c); err == nil { path = c; break } }
        }
    }
    if path == "" {
        names, err := listImageNames(req.Dir)
        if err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
        if req.Index < 0 || req.Index >= len(names) { http.Error(w, "index out of range", http.StatusBadRequest); return }
        path = filepath.Join(req.Dir, names[req.Index])
    }
    f, err := os.Open(path)
    if err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
    defer f.Close()
    img, _, err := image.Decode(f)
    if err != nil { http.Error(w, err.Error(), http.StatusBadRequest); return }
    dst := toRGBA(img)
    if req.Width>0 && req.Height>0 && (dst.Bounds().Dx()!=req.Width || dst.Bounds().Dy()!=req.Height) {
        dst = scaleNearest(dst, req.Width, req.Height)
    }
    if req.Levels != nil { applyLevels(dst, req.Levels) }
    if req.Mosaic != nil && req.Mosaic.Enabled { dst = mosaicImage(dst, max1(req.Mosaic.BlockW), max1(req.Mosaic.BlockH)) }
    if req.Poster != nil && req.Poster.Enabled { posterizeImage(dst, req.Poster.Levels) }
    if req.Palette != nil && req.Palette.Enabled && len(req.Palette.Colors)>0 {
        pals := colorsFromInts(req.Palette.Colors)
        paletteMapImage(dst, pals, req.Palette.UseLab)
    }
    w.Header().Set("Content-Type", "image/png")
    _ = png.Encode(w, dst)
}

func listImageNames(dir string) ([]string, error) {
    entries, err := os.ReadDir(dir)
    if err != nil { return nil, err }
    var names []string
    for _, e := range entries {
        if e.IsDir() { continue }
        low := strings.ToLower(e.Name())
        if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
            names = append(names, e.Name())
        }
    }
    sort.Strings(names)
    return names, nil
}

func toRGBA(src image.Image) *image.RGBA { b:=src.Bounds(); dst:=image.NewRGBA(b); draw.Draw(dst,b,src,b.Min,draw.Src); return dst }
func scaleNearest(src *image.RGBA, tw, th int) *image.RGBA {
    sw:=src.Bounds().Dx(); sh:=src.Bounds().Dy(); dst:=image.NewRGBA(image.Rect(0,0,tw,th))
    for y:=0;y<th;y++{ sy:=y*sh/th; for x:=0;x<tw;x++{ sx:=x*sw/tw; si:=src.PixOffset(sx,sy); di:=dst.PixOffset(x,y); copy(dst.Pix[di:di+4], src.Pix[si:si+4]) }}
    return dst
}
func applyLevels(img *image.RGBA, cfg *LevelsConf) {
    d:=img.Pix; b:=clampI(cfg.Black,0,255); w:=clampI(cfg.White,0,255); if w<=b{w=b+1}; g:=cfg.Gamma; if g<=0{g=1}; inv:=1.0/float64(w-b)
    for i:=0;i<len(d);i+=4{ r:=float64(d[i]); gc:=float64(d[i+1]); bc:=float64(d[i+2]); if cfg.DoGray{L:=0.299*r+0.587*gc+0.114*bc; r=L; gc=L; bc=L}
        r=math.Pow(clamp01((r-float64(b))*inv),1.0/g)*255.0; gc=math.Pow(clamp01((gc-float64(b))*inv),1.0/g)*255.0; bc=math.Pow(clamp01((bc-float64(b))*inv),1.0/g)*255.0
        if cfg.Invert { r=255-r; gc=255-gc; bc=255-bc }
        d[i]=uint8(clampI(int(r+0.5),0,255)); d[i+1]=uint8(clampI(int(gc+0.5),0,255)); d[i+2]=uint8(clampI(int(bc+0.5),0,255)) }
}
func mosaicImage(src *image.RGBA, bw, bh int) *image.RGBA {
    w:=src.Bounds().Dx(); h:=src.Bounds().Dy(); for y:=0;y<h;y+=bh{ for x:=0;x<w;x+=bw{ x2:=minI(x+bw,w); y2:=minI(y+bh,h); var rs,gs,bs,as,c uint64
        for yy:=y;yy<y2;yy++{ for xx:=x;xx<x2;xx++{ i:=src.PixOffset(xx,yy); rs+=uint64(src.Pix[i]); gs+=uint64(src.Pix[i+1]); bs+=uint64(src.Pix[i+2]); as+=uint64(src.Pix[i+3]); c++ }}
        if c==0{continue}; r:=uint8(rs/c); g:=uint8(gs/c); b:=uint8(bs/c); a:=uint8(as/c); for yy:=y;yy<y2;yy++{ for xx:=x;xx<x2;xx++{ i:=src.PixOffset(xx,yy); src.Pix[i]=r; src.Pix[i+1]=g; src.Pix[i+2]=b; src.Pix[i+3]=a } } } }
    return src
}
func posterizeImage(img *image.RGBA, levels int) { if levels<2{levels=2}; if levels>256{levels=256}; step:=255.0/float64(levels-1); d:=img.Pix; for i:=0;i<len(d);i+=4{ d[i]=uint8(roundToStep(float64(d[i]),step)); d[i+1]=uint8(roundToStep(float64(d[i+1]),step)); d[i+2]=uint8(roundToStep(float64(d[i+2]),step)) } }
func paletteMapImage(img *image.RGBA, pal []color.NRGBA, useLab bool) {
    var palLab [][3]float64; if useLab { palLab = make([][3]float64,len(pal)); for i,c := range pal { L,a,b := rgbToLab(c.R,c.G,c.B); palLab[i] = [3]float64{L,a,b} } }
    d:=img.Pix; for i:=0;i<len(d);i+=4{ if !useLab{ br,bg,bb:=int(d[i]),int(d[i+1]),int(d[i+2]); best,bd:=0,int(^uint(0)>>1); for j,c:=range pal{ dr, dg, db := br-int(c.R), bg-int(c.G), bb-int(c.B); dist:=dr*dr+dg*dg+db*db; if dist<bd{bd=dist;best=j;if bd==0{break}} }; b:=pal[best]; d[i]=b.R; d[i+1]=b.G; d[i+2]=b.B } else { L,a,b:=rgbToLab(d[i],d[i+1],d[i+2]); best:=0; bd:=1e18; for j:=range palLab{ dl:=L-palLab[j][0]; da:=a-palLab[j][1]; db:=b-palLab[j][2]; dist:=dl*dl+da*da+db*db; if dist<bd{bd=dist;best=j;if bd==0{break}} }; pc:=pal[best]; d[i]=pc.R; d[i+1]=pc.G; d[i+2]=pc.B } }
}
func colorsFromInts(v [][]int) []color.NRGBA { out:=make([]color.NRGBA,0,len(v)); for _,c:= range v { if len(c)>=3 { out=append(out, color.NRGBA{R:uint8(c[0]),G:uint8(c[1]),B:uint8(c[2]),A:255}) } }; return out }
func clampI(v,lo,hi int) int { if v<lo {return lo}; if v>hi {return hi}; return v }
func minI(a,b int) int { if a<b {return a}; return b }
func max1(v int) int { if v<1 {return 1}; return v }
func clamp01(v float64) float64 { if v<0 {return 0}; if v>1 {return 1}; return v }
func roundToStep(v, step float64) float64 { return math.Round(v/step)*step }
func srgbToLin(c float64) float64 { if c<=0.04045 { return c/12.92 }; return math.Pow((c+0.055)/1.055, 2.4) }
func rgbToLab(r, g, b uint8) (float64,float64,float64) {
    R:=srgbToLin(float64(r)/255.0); G:=srgbToLin(float64(g)/255.0); B:=srgbToLin(float64(b)/255.0)
    X:=R*0.4124564 + G*0.3575761 + B*0.1804375; Y:=R*0.2126729 + G*0.7151522 + B*0.0721750; Z:=R*0.0193339 + G*0.1191920 + B*0.9503041
    Xn,Yn,Zn:=0.95047,1.0,1.08883; x:=X/Xn; y:=Y/Yn; z:=Z/Zn; e:=0.008856; k:=903.3
    fx:=func(t float64) float64 { if t>e { return math.Cbrt(t) }; return (k*t+16)/116 }
    Fx, Fy, Fz := fx(x), fx(y), fx(z)
    L:=116*Fy-16; a:=500*(Fx-Fy); b2:=200*(Fy-Fz); return L,a,b2
}
