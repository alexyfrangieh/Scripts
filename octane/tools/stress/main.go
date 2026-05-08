package main

import (
    "flag"
    "fmt"
    "image"
    "image/color"
    "image/draw"
    "image/png"
    "math"
    "math/rand"
    "os"
    "runtime"
    "sync"
    "sync/atomic"
    "time"
)

// Lightweight copies of image ops from main.go (to avoid importing main package)
type LevelsConf struct {
    DoGray bool
    Black  int
    White  int
    Gamma  float64
    Invert bool
}

func clampI(v, lo, hi int) int { if v<lo {return lo}; if v>hi {return hi}; return v }
func minI(a,b int) int { if a<b {return a}; return b }
func max1(v int) int { if v<1 {return 1}; return v }
func clamp01(v float64) float64 { if v<0 {return 0}; if v>1 {return 1}; return v }

func applyLevels(img *image.RGBA, cfg *LevelsConf) {
    if cfg == nil { return }
    d := img.Pix
    b := clampI(cfg.Black, 0, 255)
    w := clampI(cfg.White, 0, 255)
    if w <= b { w = b+1 }
    g := cfg.Gamma; if g <= 0 { g = 1 }
    inv := 1.0 / float64(w - b)
    for i:=0; i<len(d); i+=4 {
        r := float64(d[i])
        gch := float64(d[i+1])
        bch := float64(d[i+2])
        if cfg.DoGray {
            L := 0.299*r + 0.587*gch + 0.114*bch
            r = L; gch = L; bch = L
        }
        // fast pow via stdlib is fine here
        r = powf(clamp01((r - float64(b)) * inv), 1.0/g) * 255.0
        gch = powf(clamp01((gch - float64(b)) * inv), 1.0/g) * 255.0
        bch = powf(clamp01((bch - float64(b)) * inv), 1.0/g) * 255.0
        if cfg.Invert {
            r = 255.0 - r; gch = 255.0 - gch; bch = 255.0 - bch
        }
        d[i]   = uint8(clampI(int(r+0.5),0,255))
        d[i+1] = uint8(clampI(int(gch+0.5),0,255))
        d[i+2] = uint8(clampI(int(bch+0.5),0,255))
    }
}

func powf(a, b float64) float64 { return math.Pow(a,b) }

func mosaicImage(src *image.RGBA, bw, bh int) *image.RGBA {
    w := src.Bounds().Dx(); h := src.Bounds().Dy()
    for y:=0; y<h; y+=bh {
        for x:=0; x<w; x+=bw {
            x2 := minI(x+bw, w); y2 := minI(y+bh, h)
            var rs,gs,bs,as uint64; var cnt uint64
            for yy:=y; yy<y2; yy++ {
                for xx:=x; xx<x2; xx++ {
                    i := src.PixOffset(xx, yy)
                    rs += uint64(src.Pix[i])
                    gs += uint64(src.Pix[i+1])
                    bs += uint64(src.Pix[i+2])
                    as += uint64(src.Pix[i+3])
                    cnt++
                }
            }
            if cnt == 0 { continue }
            r := uint8(rs/cnt); g := uint8(gs/cnt); b := uint8(bs/cnt); a := uint8(as/cnt)
            for yy:=y; yy<y2; yy++ {
                for xx:=x; xx<x2; xx++ {
                    i := src.PixOffset(xx, yy)
                    src.Pix[i]=r; src.Pix[i+1]=g; src.Pix[i+2]=b; src.Pix[i+3]=a
                }
            }
        }
    }
    return src
}

func posterizeImage(img *image.RGBA, levels int) {
    if levels < 2 { levels = 2 }
    if levels > 256 { levels = 256 }
    step := 255.0 / float64(levels-1)
    d := img.Pix
    for i:=0; i<len(d); i+=4 {
        d[i]   = uint8(roundToStep(float64(d[i]), step))
        d[i+1] = uint8(roundToStep(float64(d[i+1]), step))
        d[i+2] = uint8(roundToStep(float64(d[i+2]), step))
    }
}

func roundToStep(v, step float64) float64 { return math.Round(v/step)*step }

func paletteMapImage(img *image.RGBA, pal []color.NRGBA) {
    if len(pal) == 0 { return }
    d := img.Pix
    for i:=0; i<len(d); i+=4 {
        br, bg, bb := int(d[i]), int(d[i+1]), int(d[i+2])
        best, bd := 0, int(^uint(0)>>1)
        for j, c := range pal {
            dr := br-int(c.R); dg := bg-int(c.G); db := bb-int(c.B)
            dist := dr*dr + dg*dg + db*db
            if dist < bd { bd = dist; best = j; if bd == 0 { break } }
        }
        b := pal[best]
        d[i]=b.R; d[i+1]=b.G; d[i+2]=b.B
    }
}

func genGradient(w, h int) *image.RGBA {
    img := image.NewRGBA(image.Rect(0,0,w,h))
    // Diagonal gradient + noise
    for y:=0; y<h; y++ {
        for x:=0; x<w; x++ {
            v := uint8((x*255)/w)
            u := uint8((y*255)/h)
            n := uint8(rand.Intn(32))
            i := img.PixOffset(x,y)
            img.Pix[i]   = v
            img.Pix[i+1] = u
            img.Pix[i+2] = (v+u)/2 + n
            img.Pix[i+3] = 255
        }
    }
    return img
}

func savePNG(path string, img image.Image) error {
    f, err := os.Create(path)
    if err != nil { return err }
    defer f.Close()
    return png.Encode(f, img)
}

func main() {
    var (
        width    = flag.Int("w", 1920, "frame width")
        height   = flag.Int("h", 1080, "frame height")
        frames   = flag.Int("n", 120, "number of frames")
        workers  = flag.Int("workers", runtime.NumCPU(), "concurrent workers")
        doLevels = flag.Bool("levels", true, "apply levels")
        doMosaic = flag.Bool("mosaic", true, "apply mosaic")
        blkW     = flag.Int("blkW", 8, "mosaic block width")
        blkH     = flag.Int("blkH", 8, "mosaic block height")
        doPost   = flag.Bool("poster", true, "apply posterize")
        levelsN  = flag.Int("levelsN", 8, "posterize levels")
        doPal    = flag.Bool("palette", true, "apply palette map")
        outDir   = flag.String("out", "", "optional output dir for a few sample frames")
        sampleOut= flag.Int("sampleOut", 3, "number of frames to save when out dir set")
    )
    flag.Parse()

    runtime.GOMAXPROCS(*workers)
    rand.Seed(time.Now().UnixNano())

    // Prepare a base frame to copy from for stability
    base := genGradient(*width, *height)
    pal := []color.NRGBA{
        {R:0, G:0, B:0, A:255}, {R:255, G:255, B:255, A:255},
        {R:0, G:255, B:0, A:255}, {R:41, G:121, B:255, A:255},
        {R:255, G:0, B:0, A:255}, {R:255, G:200, B:0, A:255},
    }
    lvl := &LevelsConf{DoGray:false, Black:0, White:255, Gamma:1.0, Invert:false}

    type job struct{ idx int }
    jobs := make(chan job, *workers*2)
    var done int64
    var wg sync.WaitGroup

    start := time.Now()
    for w := 0; w < *workers; w++ {
        wg.Add(1)
        go func(id int) {
            defer wg.Done()
            for j := range jobs {
                // Work on a copy
                dst := image.NewRGBA(base.Bounds())
                draw.Draw(dst, dst.Bounds(), base, base.Bounds().Min, draw.Src)
                if *doLevels { applyLevels(dst, lvl) }
                if *doMosaic { mosaicImage(dst, max1(*blkW), max1(*blkH)) }
                if *doPost { posterizeImage(dst, *levelsN) }
                if *doPal { paletteMapImage(dst, pal) }
                if *outDir != "" && j.idx < *sampleOut {
                    os.MkdirAll(*outDir, 0755)
                    _ = savePNG(fmt.Sprintf("%s/frame_%06d.png", *outDir, j.idx+1), dst)
                }
                atomic.AddInt64(&done, 1)
            }
        }(w)
    }
    for i:=0; i<*frames; i++ { jobs <- job{idx:i} }
    close(jobs)
    // Progress reporter
    go func(total int) {
        ticker := time.NewTicker(500 * time.Millisecond)
        defer ticker.Stop()
        for range ticker.C {
            d := atomic.LoadInt64(&done)
            if int(d) >= total { return }
            elapsed := time.Since(start).Seconds()
            rate := float64(d)/elapsed
            fmt.Printf("\rProgress: %d/%d (%.1f%%)  Rate: %.1f fps", d, total, 100*float64(d)/float64(total), rate)
        }
    }(*frames)
    wg.Wait()
    elapsed := time.Since(start).Seconds()
    total := float64(*frames)
    rate := total/elapsed
    fmt.Printf("\nDone %d frames in %.2fs  -> %.1f fps  (workers=%d, %dx%d)\n", *frames, elapsed, rate, *workers, *width, *height)
}
