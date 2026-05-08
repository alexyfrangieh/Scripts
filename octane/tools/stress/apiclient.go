package main

import (
    "bytes"
    "encoding/json"
    "flag"
    "fmt"
    "io"
    "net/http"
    "runtime"
    "sync"
    "sync/atomic"
    "time"
)

type LevelsConf struct{ DoGray bool `json:"doGray"`; Black int `json:"black"`; White int `json:"white"`; Gamma float64 `json:"gamma"`; Invert bool `json:"invert"` }
type MosaicConf struct{ Enabled bool `json:"enabled"`; BlockW int `json:"blockW"`; BlockH int `json:"blockH"` }
type PosterConf struct{ Enabled bool `json:"enabled"`; Levels int `json:"levels"` }
type PaletteConf struct{ Enabled bool `json:"enabled"`; UseLab bool `json:"useLab"`; Colors [][]int `json:"colors"` }

type ProcReq struct {
    Dir     string       `json:"dir"`
    Index   int          `json:"index"`
    Prefix  string       `json:"prefix"`
    Pad     int          `json:"pad"`
    Width   int          `json:"width"`
    Height  int          `json:"height"`
    Levels  *LevelsConf  `json:"levels"`
    Mosaic  *MosaicConf  `json:"mosaic"`
    Poster  *PosterConf  `json:"posterize"`
    Palette *PaletteConf `json:"palette"`
}

func main() {
    var (
        base   = flag.String("base", "http://127.0.0.1:61234", "server base URL")
        dir    = flag.String("dir", "/mnt/raid0/octane/sources/pink_panther_frames/003", "source dir")
        from   = flag.Int("from", 0, "start index (inclusive)")
        to     = flag.Int("to", 199, "end index (inclusive)")
        width  = flag.Int("w", 1920, "width")
        height = flag.Int("h", 1080, "height")
        conc   = flag.Int("c", runtime.NumCPU(), "concurrency")
        disable = flag.Bool("noproc", true, "disable processing (levels/mosaic/poster/palette)")
        timeout = flag.Duration("t", 10*time.Second, "per request timeout")
    )
    flag.Parse()

    client := &http.Client{ Timeout: *timeout }
    type job struct{ idx int }
    jobs := make(chan job, *conc*2)
    var done int64
    start := time.Now()
    var wg sync.WaitGroup

    for i := 0; i < *conc; i++ {
        wg.Add(1)
        go func() {
            defer wg.Done()
            for j := range jobs {
                req := ProcReq{ Dir: *dir, Index: j.idx, Prefix: "frame_", Pad: 5, Width: *width, Height: *height }
                if !*disable {
                    req.Levels = &LevelsConf{ DoGray:false, Black:0, White:255, Gamma:1.0 }
                    req.Mosaic = &MosaicConf{ Enabled:true, BlockW:8, BlockH:8 }
                }
                body, _ := json.Marshal(req)
                httpReq, _ := http.NewRequest("POST", *base+"/api/process-frame", bytes.NewReader(body))
                httpReq.Header.Set("Content-Type", "application/json")
                resp, err := client.Do(httpReq)
                if err != nil { continue }
                _, _ = io.Copy(io.Discard, resp.Body)
                resp.Body.Close()
                if resp.StatusCode == 200 { atomic.AddInt64(&done, 1) }
            }
        }()
    }
    go func(){ for i:=*from; i<=*to; i++ { jobs <- job{idx:i} }; close(jobs) }()
    // progress
    total := int64(*to - *from + 1)
    ticker := time.NewTicker(500*time.Millisecond)
    defer ticker.Stop()
    go func() {
        for range ticker.C {
            d := atomic.LoadInt64(&done)
            if d >= total { return }
            rate := float64(d) / time.Since(start).Seconds()
            fmt.Printf("\rProgress: %d/%d  Rate: %.1f req/s", d, total, rate)
        }
    }()
    wg.Wait()
    elapsed := time.Since(start).Seconds()
    d := atomic.LoadInt64(&done)
    fmt.Printf("\nDone %d in %.2fs  -> %.1f req/s  (concurrency=%d, %dx%d)\n", d, elapsed, float64(d)/elapsed, *conc, *width, *height)
}

