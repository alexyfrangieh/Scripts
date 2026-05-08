### Technical Specification: Text Slot Machine Functionality

This note tracks the requirements and current implementation details for the Slot Machine (reels) view.

---

## Core Mechanics

1. **Reel Structure** – Each reel streams from its own text source. Files are treated as circular buffers so the content wraps seamlessly.
2. **Speed Control** – The `speed` slider is a multiplier of the base step (1 line/frame). Negative values accumulate fractional offsets until a full line scrolls. Direction is configured separately per track.
3. **Direction** – `dir` is independent of speed. Valid values: `up` / `down`.

## Per-Reel Configuration

| Property       | Notes |
| -------------- | ----- |
| `Start`        | Integer offset or `'random'`. Random resolves once on export start (`resolvedStart`). |
| `Offset`       | Runtime offset updated by the animation loop. |
| `Speed`        | Multiplier in the range -2..2 (fractional support built in). |
| `Dir`          | `up` / `down`. |
| `Align`        | `left`, `right`, `center` (center uses pseudo-grid alignment). |
| `Lines`        | Loaded text file (array of strings). Falls back to shared sample when “Use Text sample” is enabled. |

Optional “glitch” behaviour still to be implemented: pause, brief reversal, and speed spikes before returning to normal motion.

## Rendering / Preview Sync

- Chroma: The Slot Machine “Chroma” dropdown mirrors the Block aliasing selector. Updates go through `state.aliasMode` so both block and reels exports share the same quantisation mode.
- Alpha: FG α (transparent background) and BG α (hollow) checkboxes mirror the Block panel and drive `state.alphaBG` / `state.hollowBG`. Preview checkerboard and export payloads reflect whichever mode is active.
- Tracks UI (`columns-tracks`): Rebuilt when column count changes. Each track row binds file inputs, start offsets, direction, speed, and alignment.
- Playback (`slots-play`): Toggles the animation loop; exports always render deterministic positions based on saved offsets at queue time.

## Implementation Hooks

```js
// Ensure track array matches column count
ensureReelsSize();

// Resolve random starts before export/playback
resolveRandomStarts();

// Animation step (called via rAF)
advanceReels(deltaMs);

// Rendering
renderReelsLayer(ctx, metrics, reelsState);
```

Exports ship the full `reelsState` structure (columns, gutter, per-track data) alongside the standard render settings so the Go renderer can produce identical frames server-side.
