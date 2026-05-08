package exporter

import (
	"image"
	"image/color"
	"image/draw"

	"golang.org/x/image/font"
	"golang.org/x/image/font/basicfont"
	"golang.org/x/image/math/fixed"
)

func renderCellGrid(width, height, cellW, cellH, gutter int, bg color.Color, cells [][]Cell, face font.Face, offsetX, offsetY int) *image.RGBA {
	if cellW <= 0 {
		cellW = 8
	}
	if cellH <= 0 {
		cellH = 16
	}
	if gutter < 0 {
		gutter = 0
	}

	dst := image.NewRGBA(image.Rect(0, 0, width, height))
	draw.Draw(dst, dst.Bounds(), &image.Uniform{C: bg}, image.Point{}, draw.Src)

	if face == nil {
		face = basicfont.Face7x13
	}

	for rowIdx, row := range cells {
		for colIdx, cell := range row {
			x := offsetX + colIdx*(cellW+gutter)
			y := offsetY + rowIdx*(cellH+gutter)
			cellRect := image.Rect(x, y, x+cellW, y+cellH)
			draw.Draw(dst, cellRect, &image.Uniform{C: cell.BG}, image.Point{}, draw.Src)

			if cell.Ch == 0 {
				continue
			}
			d := &font.Drawer{
				Dst:  dst,
				Src:  image.NewUniform(cell.FG),
				Face: face,
				Dot:  fixed.Point26_6{X: fixed.Int26_6((x) * 64), Y: fixed.Int26_6((y + cellH) * 64)},
			}
			d.DrawString(string(cell.Ch))
		}
	}

	return dst
}
