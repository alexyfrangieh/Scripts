package exporter

import (
	"encoding/hex"
	"encoding/json"
	"errors"
	"image"
	"image/color"
	"image/draw"
	"image/png"
	"io"
	"math"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"

	"golang.org/x/image/font"
	"golang.org/x/image/font/opentype"
)

var errInvalidColor = errors.New("invalid color format")

func parseHexColor(s string) (color.RGBA, error) {
	var c color.RGBA
	c.A = 0xff
	if len(s) == 0 {
		return c, errInvalidColor
	}
	if s[0] != '#' {
		return c, errInvalidColor
	}
	hexPart := s[1:]
	switch len(hexPart) {
	case 3:
		r := string([]byte{hexPart[0], hexPart[0]})
		g := string([]byte{hexPart[1], hexPart[1]})
		b := string([]byte{hexPart[2], hexPart[2]})
		hexPart = r + g + b
	case 6:
	default:
		return c, errInvalidColor
	}
	b, err := hex.DecodeString(hexPart)
	if err != nil || len(b) != 3 {
		return c, errInvalidColor
	}
	c.R, c.G, c.B = b[0], b[1], b[2]
	return c, nil
}

// ParseHexColor exposes the internal hex parser for callers that need it.
func ParseHexColor(s string) (color.RGBA, error) {
	return parseHexColor(s)
}

func ColorsFromInts(v [][]int) []color.NRGBA {
	out := make([]color.NRGBA, 0, len(v))
	for _, c := range v {
		if len(c) >= 3 {
			out = append(out, color.NRGBA{R: uint8(clampI(c[0], 0, 255)), G: uint8(clampI(c[1], 0, 255)), B: uint8(clampI(c[2], 0, 255)), A: 0xff})
		}
	}
	return out
}

func srgbToLin(c float64) float64 {
	if c <= 0.04045 {
		return c / 12.92
	}
	return math.Pow((c+0.055)/1.055, 2.4)
}

func tern[T any](cond bool, a, b T) T {
	if cond {
		return a
	}
	return b
}

func clamp01(v float64) float64 {
	if v < 0 {
		return 0
	}
	if v > 1 {
		return 1
	}
	return v
}

func clampI(v, lo, hi int) int {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

func pow(a, b float64) float64 {
	return math.Pow(a, b)
}

func roundToStep(v, step float64) float64 {
	return math.Round(v/step) * step
}

func Max1(v int) int {
	if v < 1 {
		return 1
	}
	return v
}

func hsvToRgb(h, s, v float64) (uint8, uint8, uint8) {
	if s <= 0 {
		c := uint8(v*255 + 0.5)
		return c, c, c
	}
	h6 := h * 6
	i := int(math.Floor(h6))
	f := h6 - float64(i)
	p := v * (1 - s)
	q := v * (1 - s*f)
	t := v * (1 - s*(1-f))
	var r, g, b float64
	switch i % 6 {
	case 0:
		r, g, b = v, t, p
	case 1:
		r, g, b = q, v, p
	case 2:
		r, g, b = p, v, t
	case 3:
		r, g, b = p, q, v
	case 4:
		r, g, b = t, p, v
	default:
		r, g, b = v, p, q
	}
	return uint8(r*255 + 0.5), uint8(g*255 + 0.5), uint8(b*255 + 0.5)
}

func rgbToLab(r, g, b uint8) (float64, float64, float64) {
	R := srgbToLin(float64(r) / 255.0)
	G := srgbToLin(float64(g) / 255.0)
	B := srgbToLin(float64(b) / 255.0)
	X := R*0.4124564 + G*0.3575761 + B*0.1804375
	Y := R*0.2126729 + G*0.7151522 + B*0.0721750
	Z := R*0.0193339 + G*0.1191920 + B*0.9503041
	Xn, Yn, Zn := 0.95047, 1.0, 1.08883
	x := X / Xn
	y := Y / Yn
	z := Z / Zn
	e := 0.008856
	k := 903.3
	fx := tern(x > e, math.Cbrt(x), (k*x+16)/116)
	fy := tern(y > e, math.Cbrt(y), (k*y+16)/116)
	fz := tern(z > e, math.Cbrt(z), (k*z+16)/116)
	L := 116*fy - 16
	a := 500 * (fx - fy)
	b2 := 200 * (fy - fz)
	return L, a, b2
}

// --- Image helpers shared by Strobos/Gonia ---

func ToRGBA(src image.Image) *image.RGBA {
	b := src.Bounds()
	dst := image.NewRGBA(b)
	draw.Draw(dst, b, src, b.Min, draw.Src)
	return dst
}

func ScaleNearest(src *image.RGBA, tw, th int) *image.RGBA {
	sw := src.Bounds().Dx()
	sh := src.Bounds().Dy()
	dst := image.NewRGBA(image.Rect(0, 0, tw, th))
	for y := 0; y < th; y++ {
		sy := y * sh / th
		for x := 0; x < tw; x++ {
			sx := x * sw / tw
			si := src.PixOffset(sx, sy)
			di := dst.PixOffset(x, y)
			copy(dst.Pix[di:di+4], src.Pix[si:si+4])
		}
	}
	return dst
}

func ApplyLevels(img *image.RGBA, cfg *LevelsConf) {
	if cfg == nil {
		return
	}
	d := img.Pix
	b := clampI(cfg.Black, 0, 255)
	w := clampI(cfg.White, 0, 255)
	if w <= b {
		w = b + 1
	}
	g := cfg.Gamma
	if g <= 0 {
		g = 1
	}
	inv := 1.0 / float64(w-b)
	for i := 0; i < len(d); i += 4 {
		r := float64(d[i])
		gch := float64(d[i+1])
		bch := float64(d[i+2])
		if cfg.DoGray {
			L := 0.299*r + 0.587*gch + 0.114*bch
			r = L
			gch = L
			bch = L
		}
		r = pow(clamp01((r-float64(b))*inv), 1.0/g) * 255.0
		gch = pow(clamp01((gch-float64(b))*inv), 1.0/g) * 255.0
		bch = pow(clamp01((bch-float64(b))*inv), 1.0/g) * 255.0
		if cfg.Invert {
			r = 255.0 - r
			gch = 255.0 - gch
			bch = 255.0 - bch
		}
		d[i] = uint8(clampI(int(r+0.5), 0, 255))
		d[i+1] = uint8(clampI(int(gch+0.5), 0, 255))
		d[i+2] = uint8(clampI(int(bch+0.5), 0, 255))
	}
}

func MosaicImage(src *image.RGBA, bw, bh int) *image.RGBA {
	if bw <= 1 && bh <= 1 {
		return src
	}
	w := src.Bounds().Dx()
	h := src.Bounds().Dy()
	for y := 0; y < h; y += bh {
		for x := 0; x < w; x += bw {
			x2 := minI(x+bw, w)
			y2 := minI(y+bh, h)
			var rs, gs, bs, as uint64
			var cnt uint64
			for yy := y; yy < y2; yy++ {
				for xx := x; xx < x2; xx++ {
					i := src.PixOffset(xx, yy)
					rs += uint64(src.Pix[i])
					gs += uint64(src.Pix[i+1])
					bs += uint64(src.Pix[i+2])
					as += uint64(src.Pix[i+3])
					cnt++
				}
			}
			if cnt == 0 {
				continue
			}
			r := uint8(rs / cnt)
			g := uint8(gs / cnt)
			b := uint8(bs / cnt)
			a := uint8(as / cnt)
			for yy := y; yy < y2; yy++ {
				for xx := x; xx < x2; xx++ {
					i := src.PixOffset(xx, yy)
					src.Pix[i], src.Pix[i+1], src.Pix[i+2], src.Pix[i+3] = r, g, b, a
				}
			}
		}
	}
	return src
}

func PosterizeImage(img *image.RGBA, levels int) {
	if levels < 2 {
		levels = 2
	}
	if levels > 256 {
		levels = 256
	}
	step := 255.0 / float64(levels-1)
	d := img.Pix
	for i := 0; i < len(d); i += 4 {
		d[i] = uint8(roundToStep(float64(d[i]), step))
		d[i+1] = uint8(roundToStep(float64(d[i+1]), step))
		d[i+2] = uint8(roundToStep(float64(d[i+2]), step))
	}
}

// PaletteMapImage exposes the palette remapper for clients.
func PaletteMapImage(img *image.RGBA, pal []color.NRGBA, useLab bool) {
	paletteMapImage(img, pal, useLab)
}

// --- Shared pipeline configs ---

type LevelsConf struct {
	DoGray bool    `json:"doGray"`
	Black  int     `json:"black"`
	White  int     `json:"white"`
	Gamma  float64 `json:"gamma"`
	Invert bool    `json:"invert"`
}

type MosaicConf struct {
	Enabled bool `json:"enabled"`
	BlockW  int  `json:"blockW"`
	BlockH  int  `json:"blockH"`
}

type PosterConf struct {
	Enabled bool `json:"enabled"`
	Levels  int  `json:"levels"`
}

type PaletteConf struct {
	Enabled bool    `json:"enabled"`
	UseLab  bool    `json:"useLab"`
	Colors  [][]int `json:"colors"`
}

func minI(a, b int) int {
	if a < b {
		return a
	}
	return b
}

func resolveAssetPath(rel string) string {
	if rel == "" {
		return ""
	}
	if filepath.IsAbs(rel) {
		return rel
	}

	candidates := []string{rel}
	if root := os.Getenv("OCTANE_ROOT"); root != "" {
		candidates = append(candidates, filepath.Join(root, rel))
	}
	if exe, err := os.Executable(); err == nil {
		exeDir := filepath.Dir(exe)
		candidates = append(candidates,
			filepath.Join(exeDir, rel),
			filepath.Join(filepath.Dir(exeDir), rel),
		)
	}
	if runtime.GOOS != "windows" {
		if wd, err := os.Getwd(); err == nil {
			candidates = append(candidates, filepath.Join(wd, rel))
		}
	}

	seen := map[string]struct{}{}
	for _, cand := range candidates {
		if cand == "" {
			continue
		}
		if _, ok := seen[cand]; ok {
			continue
		}
		seen[cand] = struct{}{}
		if _, err := os.Stat(cand); err == nil {
			return cand
		}
	}
	return rel
}

func LoadFaceFromPath(path string, cellH int) (font.Face, error) {
	if path == "" {
		return nil, os.ErrNotExist
	}
	if cellH <= 0 {
		cellH = 16
	}
	clean := strings.TrimSpace(path)
	if strings.HasPrefix(clean, "http://") || strings.HasPrefix(clean, "https://") {
		return nil, os.ErrInvalid
	}
	clean = strings.ReplaceAll(clean, "\\", "/")
	clean = strings.TrimPrefix(clean, "./")
	clean = strings.TrimPrefix(clean, "/")
	if clean == "" {
		return nil, os.ErrNotExist
	}
	if !strings.HasPrefix(clean, "web/") {
		if strings.HasPrefix(clean, "fonts/") {
			clean = filepath.Join("web", clean)
		} else {
			clean = filepath.Join("web", "fonts", clean)
		}
	}
	full := resolveAssetPath(filepath.Clean(clean))
	ttf, err := os.ReadFile(full)
	if err != nil {
		return nil, err
	}
	ft, err := opentype.Parse(ttf)
	if err != nil {
		return nil, err
	}
	return opentype.NewFace(ft, &opentype.FaceOptions{Size: float64(cellH), DPI: 72, Hinting: font.HintingFull})
}

func LoadFaceForFontID(fontID string, cellH int, manifestPath string) (font.Face, error) {
	if cellH <= 0 {
		cellH = 16
	}
	if manifestPath == "" {
		manifestPath = "web/fonts/fonts.json"
	}
	manifestPath = resolveAssetPath(manifestPath)
	data, err := os.ReadFile(manifestPath)
	if err != nil {
		return nil, err
	}
	var arr []map[string]any
	if err := json.Unmarshal(data, &arr); err != nil {
		return nil, err
	}
	var rel string
	for _, it := range arr {
		idv, ok := it["id"]
		if !ok {
			idv = it["filename"]
		}
		id := ""
		if s, ok := idv.(string); ok {
			id = s
		}
		if id != fontID {
			continue
		}
		if pv, ok := it["path"]; ok {
			if s, ok2 := pv.(string); ok2 {
				rel = s
			}
		}
		break
	}
	if rel == "" {
		return nil, os.ErrNotExist
	}
	rel = strings.TrimPrefix(rel, "/")
	baseDir := filepath.Dir(manifestPath)
	full := resolveAssetPath(filepath.Join(baseDir, rel))
	ttf, err := os.ReadFile(full)
	if err != nil {
		return nil, err
	}
	ft, err := opentype.Parse(ttf)
	if err != nil {
		return nil, err
	}
	face, err := opentype.NewFace(ft, &opentype.FaceOptions{Size: float64(cellH), DPI: 72, Hinting: font.HintingFull})
	if err != nil {
		return nil, err
	}
	return face, nil
}

func LoadDefaultFace(cellH int, manifestPath string) (font.Face, error) {
	if cellH <= 0 {
		cellH = 16
	}
	if manifestPath == "" {
		manifestPath = "web/fonts/fonts.json"
	}
	manifestPath = resolveAssetPath(manifestPath)
	data, err := os.ReadFile(manifestPath)
	if err != nil {
		return nil, err
	}
	var arr []map[string]any
	if err := json.Unmarshal(data, &arr); err != nil {
		return nil, err
	}

	coerceInt := func(v any) int {
		switch t := v.(type) {
		case float64:
			return int(t)
		case int:
			return t
		case string:
			n, err := strconv.Atoi(strings.TrimSpace(t))
			if err == nil {
				return n
			}
		}
		return 0
	}

	idx := -1
	for i, it := range arr {
		w := coerceInt(it["width"])
		h := coerceInt(it["height"])
		if w == 8 && h == 16 {
			idx = i
			break
		}
		if idx < 0 {
			idx = i
		}
	}
	if idx < 0 {
		return nil, os.ErrNotExist
	}
	rel := ""
	if pv, ok := arr[idx]["path"]; ok {
		if s, ok2 := pv.(string); ok2 {
			rel = s
		}
	}
	if rel == "" {
		return nil, os.ErrNotExist
	}
	rel = strings.TrimPrefix(rel, "/")
	baseDir := filepath.Dir(manifestPath)
	full := resolveAssetPath(filepath.Join(baseDir, rel))
	ttf, err := os.ReadFile(full)
	if err != nil {
		return nil, err
	}
	ft, err := opentype.Parse(ttf)
	if err != nil {
		return nil, err
	}
	face, err := opentype.NewFace(ft, &opentype.FaceOptions{Size: float64(cellH), DPI: 72, Hinting: font.HintingFull})
	if err != nil {
		return nil, err
	}
	return face, nil
}

func PngEncode(w io.Writer, img image.Image) error {
	return png.Encode(w, img)
}
