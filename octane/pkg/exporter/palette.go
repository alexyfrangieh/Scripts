package exporter

import (
	"image"
	"image/color"
)

// paletteMapImage remaps the pixels of img to the closest palette entry.
func paletteMapImage(img *image.RGBA, pal []color.NRGBA, useLab bool) {
	var palLab [][3]float64
	if useLab {
		palLab = make([][3]float64, len(pal))
		for i, c := range pal {
			L, a, b := rgbToLab(c.R, c.G, c.B)
			palLab[i] = [3]float64{L, a, b}
		}
	}
	d := img.Pix
	for i := 0; i < len(d); i += 4 {
		if !useLab {
			br, bg, bb := int(d[i]), int(d[i+1]), int(d[i+2])
			best, bestDist := 0, int(^uint(0)>>1)
			for idx, c := range pal {
				dr := br - int(c.R)
				dg := bg - int(c.G)
				db := bb - int(c.B)
				dist := dr*dr + dg*dg + db*db
				if dist < bestDist {
					bestDist = dist
					best = idx
					if bestDist == 0 {
						break
					}
				}
			}
			chosen := pal[best]
			d[i], d[i+1], d[i+2] = chosen.R, chosen.G, chosen.B
		} else {
			L, a, b := rgbToLab(d[i], d[i+1], d[i+2])
			best := 0
			bestDist := 1e18
			for idx := range palLab {
				dl := L - palLab[idx][0]
				da := a - palLab[idx][1]
				db := b - palLab[idx][2]
				dist := dl*dl + da*da + db*db
				if dist < bestDist {
					bestDist = dist
					best = idx
					if bestDist == 0 {
						break
					}
				}
			}
			chosen := pal[best]
			d[i], d[i+1], d[i+2] = chosen.R, chosen.G, chosen.B
		}
	}
}
