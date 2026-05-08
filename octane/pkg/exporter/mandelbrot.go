package exporter

import (
	"encoding/json"
	"image"
	"image/color"
	"math"

	"golang.org/x/image/font"
)

// Master describes the shared rendering configuration inherited from the UI.
type Master struct {
	W, H  int
	CellW int
	CellH int
	FGHex string
	BGHex string
	// FontsManifestPath points to the fonts.json manifest. Optional; defaults to web/fonts/fonts.json.
	FontsManifestPath string
}

// GeneratorFactory exposes a constructor for generators that can be registered.
type GeneratorFactory func() Generator

// Generator is implemented by exported generator types such as Mandelbrot.
type Generator interface {
	Init(master Master, params json.RawMessage) error
	Render(frame int) (image.Image, error)
}

// MandelbrotParams defines configurable parameters for the Mandelbrot generator.
type MandelbrotParams struct {
	CX             float64 `json:"cx"`
	CY             float64 `json:"cy"`
	Span           float64 `json:"span"`
	MaxIter        int     `json:"maxIter"`
	AutoZoom       bool    `json:"autoZoom"`
	ZoomFac        float64 `json:"zoomFac"`
	Palette        string  `json:"palette"`
	HueShift       int     `json:"hueShift"`
	Mode           string  `json:"mode"`
	AsciiRamp      string  `json:"asciiRamp"`
	AsciiLevels    int     `json:"asciiLevels"`
	FontID         string  `json:"fontId"`
	PaletteColors  [][]int `json:"paletteColors"`
	UseLab         bool    `json:"useLab"`
	Recenter       bool    `json:"recenter"`
	ExcludeBlack   bool    `json:"excludeBlack"`
	TrimPercent    float64 `json:"trimPercent"`
	Levels         int     `json:"levels"`
	PaletteMinLuma float64 `json:"paletteMinLuma"`
}

// MandelbrotGenerator renders Mandelbrot sets as RGB, ASCII, or semigraphics output.
type MandelbrotGenerator struct {
	w, h           int
	cx, cy         float64
	span           float64
	maxIter        int
	autoZoom       bool
	zoomFac        float64
	palette        string
	hueShift       int
	mode           string
	face           font.Face
	asciiRamp      string
	asciiLevels    int
	fontID         string
	palColors      []color.NRGBA
	useLab         bool
	cellW          int
	cellH          int
	fg             color.Color
	bg             color.Color
	recenter       bool
	excludeBlack   bool
	trimPercent    float64
	levels         int
	paletteMinLuma float64
	iterMap        []int
	prevCX         float64
	hasPrevCX      bool

	manifestPath string
}

const defaultFontsManifest = "web/fonts/fonts.json"

// NewMandelbrotGenerator returns a ready-to-use generator.
func NewMandelbrotGenerator() *MandelbrotGenerator {
	return &MandelbrotGenerator{}
}

// Init configures the generator using the master settings and JSON parameters.
func (g *MandelbrotGenerator) Init(master Master, rawParams json.RawMessage) error {
	g.manifestPath = master.FontsManifestPath
	if g.manifestPath == "" {
		g.manifestPath = defaultFontsManifest
	}

	p := MandelbrotParams{
		CX:          -0.743643887037151,
		CY:          0.13182590420533,
		Span:        2.5,
		MaxIter:     80,
		AutoZoom:    true,
		ZoomFac:     0.985,
		Palette:     "rainbow",
		HueShift:    0,
		Mode:        "image",
		AsciiRamp:   " .:-=+*#%@",
		AsciiLevels: 0,
	}
	_ = json.Unmarshal(rawParams, &p)

	g.w, g.h = master.W, master.H
	g.cellW, g.cellH = master.CellW, master.CellH
	g.cx, g.cy = p.CX, p.CY
	if p.Span <= 0 {
		p.Span = 2.5
	}
	g.span = p.Span
	if p.MaxIter <= 0 {
		p.MaxIter = 80
	}
	g.maxIter = p.MaxIter
	g.autoZoom = p.AutoZoom
	if p.ZoomFac <= 0 || p.ZoomFac >= 1.0 {
		g.zoomFac = 0.985
	} else {
		g.zoomFac = p.ZoomFac
	}
	g.palette = p.Palette
	g.hueShift = p.HueShift
	if p.Mode == "" {
		g.mode = "image"
	} else {
		g.mode = p.Mode
	}
	g.asciiRamp = p.AsciiRamp
	g.asciiLevels = p.AsciiLevels
	g.fontID = p.FontID
	g.recenter = p.Recenter
	g.excludeBlack = p.ExcludeBlack
	if p.TrimPercent < 0 {
		p.TrimPercent = 0
	}
	if p.TrimPercent > 20 {
		p.TrimPercent = 20
	}
	g.trimPercent = p.TrimPercent
	if p.Levels < 0 {
		p.Levels = 0
	}
	if p.Levels > 256 {
		p.Levels = 256
	}
	g.levels = p.Levels
	if p.PaletteMinLuma < 0 {
		p.PaletteMinLuma = 0
	}
	if p.PaletteMinLuma > 100 {
		p.PaletteMinLuma = 100
	}
	g.paletteMinLuma = p.PaletteMinLuma / 100.0

	var palSrc [][]int
	_ = json.Unmarshal(rawParams, &struct {
		PaletteColors *[][]int `json:"paletteColors"`
		UseLab        *bool    `json:"useLab"`
	}{&palSrc, &g.useLab})
	if len(palSrc) > 0 {
		all := ColorsFromInts(palSrc)
		if g.paletteMinLuma > 0 {
			filt := make([]color.NRGBA, 0, len(all))
			for _, c := range all {
				y := 0.2126*float64(c.R)/255.0 + 0.7152*float64(c.G)/255.0 + 0.0722*float64(c.B)/255.0
				if y >= g.paletteMinLuma {
					filt = append(filt, c)
				}
			}
			if len(filt) > 0 {
				g.palColors = filt
			} else {
				g.palColors = all
			}
		} else {
			g.palColors = all
		}
	}

	if col, err := parseHexColor(master.FGHex); err == nil {
		g.fg = col
	} else {
		g.fg = color.RGBA{255, 255, 255, 255}
	}
	if col, err := parseHexColor(master.BGHex); err == nil {
		g.bg = col
	} else {
		g.bg = color.RGBA{0, 0, 0, 255}
	}

	if face, err := LoadFaceForFontID(g.fontID, g.cellH, g.manifestPath); err == nil {
		g.face = face
	} else if def, err2 := LoadDefaultFace(g.cellH, g.manifestPath); err2 == nil {
		g.face = def
	}

	return nil
}

// Render produces the image for the requested frame index.
func (g *MandelbrotGenerator) Render(frame int) (image.Image, error) {
	span := g.span
	if g.autoZoom {
		span = g.span * math.Pow(g.zoomFac, float64(frame))
	}
	if span <= 0 {
		span = 1e-6
	}

	cxUse, cyUse := g.cx, g.cy
	if g.recenter {
		cxTarget := recenterXWeighted(cxUse, cyUse, span, float64(g.h)/float64(g.w), g.maxIter)
		const alpha = 0.5
		if g.hasPrevCX {
			cxUse = (1-alpha)*g.prevCX + alpha*cxTarget
		} else {
			cxUse = cxTarget
			g.hasPrevCX = true
		}
		g.prevCX = cxUse
	}

	xmin := cxUse - span/2
	xmax := cxUse + span/2
	aspect := float64(g.h) / float64(g.w)
	ymin := cyUse - (span*aspect)/2
	ymax := cyUse + (span*aspect)/2

	buildIterRemap := func(sampleFn func(add func(it int))) (lo, hi int) {
		hist := make([]int, g.maxIter)
		total := 0
		sampleFn(func(it int) {
			if it >= 0 && it < g.maxIter {
				hist[it]++
				total++
			}
		})
		if total == 0 {
			return 0, g.maxIter - 1
		}
		cut := int(float64(total) * (g.trimPercent / 100.0))
		acc := 0
		lo = 0
		for lo < g.maxIter-1 && acc+hist[lo] <= cut {
			acc += hist[lo]
			lo++
		}
		acc = 0
		hi = g.maxIter - 1
		for hi > lo && acc+hist[hi] <= cut {
			acc += hist[hi]
			hi--
		}
		if hi <= lo {
			lo = 0
			hi = g.maxIter - 1
		}
		g.iterMap = make([]int, g.maxIter)
		for it := 0; it < g.maxIter; it++ {
			var rel float64
			if it >= g.maxIter {
				rel = 0
			} else if hi > lo {
				rel = float64(it-lo) / float64(hi-lo)
			} else {
				rel = float64(it) / float64(g.maxIter-1)
			}
			if g.levels > 1 {
				steps := float64(g.levels - 1)
				rel = math.Round(rel*steps) / steps
			}
			if rel < 0 {
				rel = 0
			}
			if rel > 1 {
				rel = 1
			}
			g.iterMap[it] = int(rel*float64(g.maxIter-1) + 0.5)
		}
		return lo, hi
	}

	switch g.mode {
	case "ascii":
		buildIterRemap(func(add func(int)) {
			cols := maxInt(1, g.w/g.cellW)
			rows := maxInt(1, g.h/g.cellH)
			for r := 0; r < rows; r++ {
				py := float64(r*g.cellH + g.cellH/2)
				ci := ymax - (py/float64(g.h-1))*(ymax-ymin)
				for c := 0; c < cols; c++ {
					px := float64(c*g.cellW + g.cellW/2)
					cr := xmin + (px/float64(g.w-1))*(xmax-xmin)
					add(g.iterate(cr, ci))
				}
			}
		})
		im := g.renderAscii(xmin, xmax, ymin, ymax)
		if rgba, ok := im.(*image.RGBA); ok {
			if len(g.palColors) > 0 {
				paletteMapImage(rgba, g.palColors, g.useLab)
			}
			return rgba, nil
		}
		return im, nil
	case "semi":
		buildIterRemap(func(add func(int)) {
			cols := maxInt(1, g.w/g.cellW)
			rows := maxInt(1, g.h/g.cellH)
			for r := 0; r < rows; r++ {
				pyTop := float64(r*g.cellH + g.cellH/4)
				pyBot := float64(r*g.cellH + (3*g.cellH)/4)
				ciTop := ymax - (pyTop/float64(g.h-1))*(ymax-ymin)
				ciBot := ymax - (pyBot/float64(g.h-1))*(ymax-ymin)
				for c := 0; c < cols; c++ {
					px := float64(c*g.cellW + g.cellW/2)
					cr := xmin + (px/float64(g.w-1))*(xmax-xmin)
					add(g.iterate(cr, ciTop))
					add(g.iterate(cr, ciBot))
				}
			}
		})
		im := g.renderSemi(xmin, xmax, ymin, ymax)
		if rgba, ok := im.(*image.RGBA); ok {
			if len(g.palColors) > 0 {
				paletteMapImage(rgba, g.palColors, g.useLab)
			}
			return rgba, nil
		}
		return im, nil
	default:
		buildIterRemap(func(add func(int)) {
			for y := 0; y < g.h; y++ {
				ci := ymax - (float64(y)/float64(g.h-1))*(ymax-ymin)
				for x := 0; x < g.w; x++ {
					cr := xmin + (float64(x)/float64(g.w-1))*(xmax-xmin)
					add(g.iterate(cr, ci))
				}
			}
		})
		img := image.NewRGBA(image.Rect(0, 0, g.w, g.h))
		for y := 0; y < g.h; y++ {
			ci := ymax - (float64(y)/float64(g.h-1))*(ymax-ymin)
			for x := 0; x < g.w; x++ {
				cr := xmin + (float64(x)/float64(g.w-1))*(xmax-xmin)
				iter := g.iterate(cr, ci)
				if iter >= g.maxIter {
					img.Set(x, y, g.colorFor(iter))
				} else {
					img.Set(x, y, g.colorFor(g.iterMap[iter]))
				}
			}
		}
		if len(g.palColors) > 0 {
			paletteMapImage(img, g.palColors, g.useLab)
		}
		return img, nil
	}
}

func (g *MandelbrotGenerator) iterate(cr, ci float64) int {
	zr, zi := 0.0, 0.0
	iter := 0
	for (zr*zr+zi*zi) <= 4.0 && iter < g.maxIter {
		tmp := zr*zr - zi*zi + cr
		zi = 2.0*zr*zi + ci
		zr = tmp
		iter++
	}
	return iter
}

func (g *MandelbrotGenerator) colorFor(iter int) color.Color {
	if iter >= g.maxIter {
		return color.RGBA{0, 0, 0, 255}
	}
	cyc := 180
	idx := (iter + g.hueShift) % cyc
	switch g.palette {
	case "gray", "grayscale":
		v := uint8(float64(idx) * 255.0 / float64(cyc-1))
		return color.RGBA{v, v, v, 255}
	case "fire":
		if idx < cyc/2 {
			t := float64(idx) / float64(cyc/2)
			r := uint8(80 + 100*t)
			g2 := uint8(0 + 40*t)
			b := uint8(0)
			return color.RGBA{r, g2, b, 255}
		}
		t := float64(idx-cyc/2) / float64(cyc/2)
		r := uint8(180 + 75*t)
		g2 := uint8(60 + 140*t)
		b := uint8(0)
		return color.RGBA{r, g2, b, 255}
	default:
		h := float64(idx) / float64(cyc)
		r, g2, b := hsvToRgb(h, 1.0, 1.0)
		return color.RGBA{r, g2, b, 255}
	}
}

func (g *MandelbrotGenerator) renderAscii(xmin, xmax, ymin, ymax float64) image.Image {
	if g.cellW <= 0 {
		g.cellW = 8
	}
	if g.cellH <= 0 {
		g.cellH = 16
	}
	cols := maxInt(1, g.w/g.cellW)
	rows := maxInt(1, g.h/g.cellH)
	cells := make([][]Cell, rows)
	rampStr := g.asciiRamp
	if rampStr == "" {
		rampStr = " .:-=+*#%@"
	}
	ramp := []rune(rampStr)
	if len(ramp) < 2 {
		ramp = []rune(" .:-=+*#%@")
	}
	for r := 0; r < rows; r++ {
		cells[r] = make([]Cell, cols)
		py := float64(r*g.cellH + g.cellH/2)
		ci := ymax - (py/float64(g.h-1))*(ymax-ymin)
		for c := 0; c < cols; c++ {
			px := float64(c*g.cellW + g.cellW/2)
			cr := xmin + (px/float64(g.w-1))*(xmax-xmin)
			iter := g.iterate(cr, ci)
			rel := 0.0
			if g.maxIter > 1 {
				rel = float64(iter) / float64(g.maxIter-1)
			}
			if g.asciiLevels > 1 {
				steps := float64(g.asciiLevels - 1)
				rel = math.Round(rel*steps) / steps
			}
			idx := int(rel*float64(len(ramp)-1) + 0.00001)
			if idx < 0 {
				idx = 0
			}
			if idx >= len(ramp) {
				idx = len(ramp) - 1
			}
			it2 := iter
			if iter < g.maxIter && len(g.iterMap) == g.maxIter {
				it2 = g.iterMap[iter]
			}
			cells[r][c] = Cell{Ch: ramp[idx], FG: g.colorFor(it2), BG: g.bg}
		}
	}
	return renderCellGrid(g.w, g.h, g.cellW, g.cellH, 0, g.bg, cells, g.face, 0, 0)
}

func (g *MandelbrotGenerator) renderSemi(xmin, xmax, ymin, ymax float64) image.Image {
	if g.cellW <= 0 {
		g.cellW = 8
	}
	if g.cellH <= 0 {
		g.cellH = 16
	}
	cols := maxInt(1, g.w/g.cellW)
	rows := maxInt(1, g.h/g.cellH)
	cells := make([][]Cell, rows)
	for r := 0; r < rows; r++ {
		cells[r] = make([]Cell, cols)
		pyTop := float64(r*g.cellH + g.cellH/4)
		pyBot := float64(r*g.cellH + (3*g.cellH)/4)
		ciTop := ymax - (pyTop/float64(g.h-1))*(ymax-ymin)
		ciBot := ymax - (pyBot/float64(g.h-1))*(ymax-ymin)
		for c := 0; c < cols; c++ {
			px := float64(c*g.cellW + g.cellW/2)
			cr := xmin + (px/float64(g.w-1))*(xmax-xmin)
			itTop := g.iterate(cr, ciTop)
			itBot := g.iterate(cr, ciBot)
			ch := '▀'
			itTop2 := itTop
			if itTop < g.maxIter && len(g.iterMap) == g.maxIter {
				itTop2 = g.iterMap[itTop]
			}
			itBot2 := itBot
			if itBot < g.maxIter && len(g.iterMap) == g.maxIter {
				itBot2 = g.iterMap[itBot]
			}
			fg := g.colorFor(itTop2)
			bg := g.colorFor(itBot2)
			if absInt(itTop-itBot) < 2 {
				ch = '█'
				fg = g.colorFor(itTop)
				bg = fg
			}
			cells[r][c] = Cell{Ch: ch, FG: fg, BG: bg}
		}
	}
	return renderCellGrid(g.w, g.h, g.cellW, g.cellH, 0, g.bg, cells, g.face, 0, 0)
}



// Cell describes an ASCII/semi cell when rendering with glyphs.
type Cell struct {
	Ch rune
	FG color.Color
	BG color.Color
}

func maxInt(a, b int) int {
	if a > b {
		return a
	}
	return b
}

func absInt(a int) int {
	if a < 0 {
		return -a
	}
	return a
}

func recenterXWeighted(cx, cy, span, aspect float64, maxIter int) float64 {
	halfW := span / 2
	samples := 201
	sumWX := 0.0
	sumW := 0.0
	for ix := 0; ix < samples; ix++ {
		tx := float64(ix) / float64(samples-1)
		cr := (cx - halfW) + tx*(2*halfW)
		zr, zi := 0.0, 0.0
		iter := 0
		for (zr*zr+zi*zi) <= 4.0 && iter < maxIter {
			tmp := zr*zr - zi*zi + cr
			zi = 2.0*zr*zi + cy
			zr = tmp
			iter++
		}
		if iter > 0 && iter < maxIter {
			rel := float64(iter) / float64(maxIter-1)
			w := math.Pow(rel, 6)
			sumWX += cr * w
			sumW += w
		}
	}
	if sumW > 0 {
		return sumWX / sumW
	}
	return cx
}
