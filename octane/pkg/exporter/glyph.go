package exporter

import (
	"image"
	"image/color"
	"image/draw"
	"regexp"
	"strings"

	"golang.org/x/image/font"
	"golang.org/x/image/font/basicfont"
	"golang.org/x/image/math/fixed"
)

// GlyphRenderRequest describes the parameters needed to render a Glyphs frame.
type GlyphRenderRequest struct {
	Width        int    `json:"width"`
	Height       int    `json:"height"`
	Text         string `json:"text"`
	FgColorHex   string `json:"fgColor"`
	BgColorHex   string `json:"bgColor"`
	ScrollPos    int    `json:"scrollPos"`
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

var wordTokenRegex = regexp.MustCompile(`\s+|\S+`)

func selectGlyphFont(req *GlyphRenderRequest) font.Face {
	path := strings.TrimSpace(req.FontPath)
	if path != "" {
		if face, err := LoadFaceFromPath(path, req.CellH); err == nil {
			return face
		}
	}
	manifest := strings.TrimSpace(req.FontManifest)
	if face, err := LoadFaceForFontID(req.FontID, req.CellH, manifest); err == nil {
		return face
	}
	if face, err := LoadDefaultFace(req.CellH, manifest); err == nil {
		return face
	}
	return basicfont.Face7x13
}

// RenderGlyphFrame renders a frame for the Glyphs app.
func RenderGlyphFrame(req *GlyphRenderRequest) (*image.RGBA, error) {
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

	fontFace := selectGlyphFont(req)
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

	numCols := req.Columns
	if numCols <= 0 {
		numCols = 1
	}

	gutterWidthInCols := req.GutterCols
	if numCols <= 1 {
		gutterWidthInCols = 0
	}

	totalGutterWidthInCols := (numCols - 1) * gutterWidthInCols
	colsAvailableForText := contentWidthInCols - totalGutterWidthInCols
	colWidthInChars := colsAvailableForText / numCols
	remainderChars := colsAvailableForText % numCols

	lines := strings.Split(req.Text, "\n")
	if req.ScrollPos > 0 {
		if req.ScrollPos < len(lines) {
			lines = lines[req.ScrollPos:]
		} else {
			lines = []string{}
		}
	}

	textToRender := strings.Join(lines, "\n")

	if req.WrapMode == "word" {
		tokens := wordTokenRegex.FindAllString(textToRender, -1)
		tokenCursor := 0
		for c := 0; c < numCols; c++ {
			if tokenCursor >= len(tokens) {
				break
			}
			currentColWidth := colWidthInChars
			if c == numCols-1 {
				currentColWidth += remainderChars
			}
			startX := (padVal + c*(colWidthInChars+gutterWidthInCols)) * cellWidth
			tokenCursor = layoutTokens(layer, tokens, tokenCursor, startX, (padVal+1)*lineHeight, currentColWidth, lineHeight, contentHeightInRows, cellWidth, fgColor, fontFace)
		}
	} else {
		charCursor := 0
		textForce := strings.Join(lines, "")
		for c := 0; c < numCols; c++ {
			if charCursor >= len(textForce) {
				break
			}
			currentColWidth := colWidthInChars
			if c == numCols-1 {
				currentColWidth += remainderChars
			}
			startX := (padVal + c*(colWidthInChars+gutterWidthInCols)) * cellWidth
			for r := 0; r < contentHeightInRows; r++ {
				if charCursor >= len(textForce) {
					break
				}
				endOfLine := charCursor + currentColWidth
				if endOfLine > len(textForce) {
					endOfLine = len(textForce)
				}
				lineText := textForce[charCursor:endOfLine]
				yPos := (padVal + r + 1) * lineHeight
				for i, char := range lineText {
					xPos := startX + i*cellWidth
					addLabel(layer, xPos, yPos, string(char), fgColor, fontFace)
				}
				charCursor += len(lineText)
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

func punchOutAlpha(dst, mask *image.RGBA) {
	basePix := dst.Pix
	maskPix := mask.Pix
	for i := 0; i < len(maskPix) && i < len(basePix); i += 4 {
		if maskPix[i+3] > 0 {
			basePix[i+3] = 0
		}
	}
}

func zeroAlpha(img *image.RGBA) {
	pix := img.Pix
	for i := 0; i < len(pix); i += 4 {
		if pix[i+3] > 0 {
			pix[i+3] = 0
		}
	}
}

func layoutTokens(img *image.RGBA, tokens []string, startIdx, x, y, colWidthChars, lineHeight, maxLines, cellWidth int, col color.Color, face font.Face) int {
	cursorX := x
	cursorY := y
	spaceWidth := cellWidth
	linesUsed := 1

	for i := startIdx; i < len(tokens); i++ {
		tok := tokens[i]
		tokWidth := len(tok) * cellWidth

		isNewline := strings.Contains(tok, "\n")
		isWhitespace := !isNewline && strings.TrimSpace(tok) == ""

		if isNewline || (cursorX > x && cursorX+tokWidth > x+colWidthChars*cellWidth) {
			cursorY += lineHeight
			cursorX = x
			linesUsed++
			if linesUsed > maxLines {
				return i
			}
			if isNewline || isWhitespace {
				continue
			}
		}

		if isWhitespace {
			cursorX += len(tok) * spaceWidth
		} else {
			for j, char := range tok {
				addLabel(img, cursorX+(j*cellWidth), cursorY, string(char), col, face)
			}
			cursorX += tokWidth
		}
	}

	return len(tokens)
}

func addLabel(img *image.RGBA, x, y int, label string, col color.Color, face font.Face) {
	point := fixed.Point26_6{X: fixed.Int26_6(x * 64), Y: fixed.Int26_6(y * 64)}
	d := &font.Drawer{
		Dst:  img,
		Src:  image.NewUniform(col),
		Face: face,
		Dot:  point,
	}
	d.DrawString(label)
}
