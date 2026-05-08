package exporter

import (
	"image"
	"image/draw"
	"math"
	"strings"
)

type GlyphReelTrack struct {
	Lines  []string
	Start  int
	Offset int
	Speed  int
	Dir    string
	Align  string
}

type GlyphReelsState struct {
	Columns     int
	GutterCols  int
	UseSample   bool
	SampleLines []string
	Tracks      []GlyphReelTrack
}

func RenderGlyphReelsFrame(req *GlyphRenderRequest, reels GlyphReelsState, frame int) (*image.RGBA, error) {
	bounds := image.Rect(0, 0, req.Width, req.Height)
	base := image.NewRGBA(bounds)
	layer := image.NewRGBA(bounds)

	bgColor, err := parseHexColor(req.BgColorHex)
	if err != nil {
		return nil, err
	}
	fgColor, err := parseHexColor(req.FgColorHex)
	if err != nil {
		return nil, err
	}

	if !req.AlphaBG {
		draw.Draw(base, bounds, &image.Uniform{C: bgColor}, image.Point{}, draw.Src)
	}

	face := selectGlyphFont(req)

	lineHeight := req.CellH + req.VSpacePx
	if lineHeight == 0 {
		lineHeight = 16
	}
	cellWidth := req.CellW
	if cellWidth == 0 {
		cellWidth = 8
	}
	padVal := 0
	if req.PadAllOn {
		padVal = 1
	}

	canvasWidthInCols := req.Width / cellWidth
	canvasHeightInRows := req.Height / lineHeight

	contentWidthInCols := canvasWidthInCols - (padVal * 2)
	contentHeightInRows := canvasHeightInRows - (padVal * 2)

	colsCount := reels.Columns
	if colsCount <= 0 {
		colsCount = req.Columns
		if colsCount <= 0 {
			colsCount = 1
		}
	}

	gutterCols := reels.GutterCols
	if gutterCols < 0 {
		gutterCols = 0
	}
	if colsCount <= 1 {
		gutterCols = 0
	}

	totalGutterWidthInCols := (colsCount - 1) * gutterCols
	usableCols := contentWidthInCols - totalGutterWidthInCols
	if usableCols <= 0 {
		usableCols = colsCount
	}
	baseColWidthCols := int(math.Max(1, math.Floor(float64(usableCols)/float64(colsCount))))

	for c := 0; c < colsCount; c++ {
		track := trackAt(reels.Tracks, c)
		lines := track.Lines
		if len(lines) == 0 {
			if reels.UseSample {
				lines = reels.SampleLines
			}
		}
		if len(lines) == 0 {
			continue
		}

		isLast := (c == colsCount-1)
		widthCols := baseColWidthCols
		if isLast {
			widthCols = usableCols - baseColWidthCols*(colsCount-1)
			if widthCols <= 0 {
				widthCols = baseColWidthCols
			}
		}
		startX := (padVal + c*(baseColWidthCols+gutterCols)) * cellWidth

		totalLines := len(lines)
		start := track.Start
		offset := track.Offset
		step := track.Speed
		if step == 0 {
			step = 1
		}
		dirSign := 1
		if strings.ToLower(track.Dir) == "up" {
			dirSign = -1
		}
		curOffset := offset + dirSign*step*frame
		pos := ((start+curOffset)%totalLines + totalLines) % totalLines

		for row := 0; row < contentHeightInRows; row++ {
			li := (pos + row) % totalLines
			raw := lines[li]
			if raw == "" {
				continue
			}
			visible := raw
			if len(visible) > widthCols {
				visible = visible[:widthCols]
			}
			padCells := 0
			switch strings.ToLower(track.Align) {
			case "right":
				padCells = widthCols - len(visible)
			case "center":
				padCells = int(math.Max(0, math.Floor(float64(widthCols-len(visible))/2)))
			}
			if padCells < 0 {
				padCells = 0
			}
			x := startX + padCells*cellWidth
			y := (padVal + row + 1) * lineHeight
			for i, ch := range visible {
				addLabel(layer, x+i*cellWidth, y, string(ch), fgColor, face)
			}
		}
	}

	if req.HollowBG {
		punchOutAlpha(base, layer)
		return base, nil
	}

	if req.AlphaFG {
		zeroAlpha(layer)
	}

	draw.Draw(base, bounds, layer, image.Point{}, draw.Over)
	return base, nil
}

func trackAt(tracks []GlyphReelTrack, idx int) GlyphReelTrack {
	if len(tracks) == 0 {
		return GlyphReelTrack{}
	}
	if idx < len(tracks) {
		return tracks[idx]
	}
	return tracks[len(tracks)-1]
}
