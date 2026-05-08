package exporter

import (
    "bytes"
    "fmt"
    "image"
    "image/png"
    "os"
    "path/filepath"
    "sort"
    "strings"
)

type StrobosConfig struct {
    SourceDir string
    Prefix    string
    Pad       int
    Width     int
    Height    int
    Levels    *LevelsConf
    Mosaic    *MosaicConf
    Poster    *PosterConf
    Palette   *PaletteConf
}

type StrobosFrameResult struct {
    Img      *image.RGBA
    Filename string
}

func ProcessStrobosFrame(cfg StrobosConfig, frameIndex int) (*StrobosFrameResult, error) {
    path, err := resolveFramePath(cfg.SourceDir, cfg.Prefix, cfg.Pad, frameIndex)
    if err != nil {
        return nil, err
    }
    fh, err := os.Open(path)
    if err != nil {
        return nil, err
    }
    defer fh.Close()

    src, _, err := image.Decode(fh)
    if err != nil {
        return nil, err
    }
    dst := ToRGBA(src)
    if cfg.Width > 0 && cfg.Height > 0 && (dst.Bounds().Dx() != cfg.Width || dst.Bounds().Dy() != cfg.Height) {
        dst = ScaleNearest(dst, cfg.Width, cfg.Height)
    }
    if cfg.Levels != nil {
        ApplyLevels(dst, cfg.Levels)
    }
    if cfg.Mosaic != nil && cfg.Mosaic.Enabled {
        MosaicImage(dst, Max1(cfg.Mosaic.BlockW), Max1(cfg.Mosaic.BlockH))
    }
    if cfg.Poster != nil && cfg.Poster.Enabled {
        PosterizeImage(dst, cfg.Poster.Levels)
    }
    if cfg.Palette != nil && cfg.Palette.Enabled && len(cfg.Palette.Colors) > 0 {
        pals := ColorsFromInts(cfg.Palette.Colors)
        PaletteMapImage(dst, pals, cfg.Palette.UseLab)
    }
    filename := fmt.Sprintf("frame_%06d.png", frameIndex)
    if cfg.Prefix != "" {
        if cfg.Pad > 0 {
            filename = fmt.Sprintf("%s%0*d.png", cfg.Prefix, cfg.Pad, frameIndex)
        } else {
            filename = fmt.Sprintf("%s%d.png", cfg.Prefix, frameIndex)
        }
    }
    return &StrobosFrameResult{Img: dst, Filename: filename}, nil
}

func resolveFramePath(dir, prefix string, pad, index int) (string, error) {
    if dir == "" {
        return "", fmt.Errorf("source directory required")
    }
    if prefix != "" {
        number := fmt.Sprintf("%d", index)
        if pad > 0 {
            number = fmt.Sprintf("%0*d", pad, index)
        }
        candidates := []string{
            filepath.Join(dir, prefix+number+".png"),
            filepath.Join(dir, prefix+number+".jpg"),
            filepath.Join(dir, prefix+number+".jpeg"),
        }
        for _, c := range candidates {
            if _, err := os.Stat(c); err == nil {
                return c, nil
            }
        }
    }
    names, err := listImageNames(dir)
    if err != nil {
        return "", err
    }
    if len(names) == 0 {
        return "", fmt.Errorf("no images in %s", dir)
    }
    idx := index
    if idx < 0 {
        idx = 0
    }
    if idx >= len(names) {
        idx = len(names) - 1
    }
    return filepath.Join(dir, names[idx]), nil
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
        name := e.Name()
        low := strings.ToLower(name)
        if strings.HasSuffix(low, ".png") || strings.HasSuffix(low, ".jpg") || strings.HasSuffix(low, ".jpeg") {
            names = append(names, name)
        }
    }
    sort.Strings(names)
    return names, nil
}

func EncodePNG(img image.Image) ([]byte, error) {
    var buf bytes.Buffer
    if err := png.Encode(&buf, img); err != nil {
        return nil, err
    }
    return buf.Bytes(), nil
}

