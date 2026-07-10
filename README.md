# Reference Silk Guard

KiCad 10 Action Plugin for checking reference designators that were accidentally
dragged close to another footprint or rotated against their footprint.

## What it checks

For each visible footprint reference text, the plugin compares:

- distance from the reference text to its own footprint body, estimated from
  an oriented rectangle around courtyard graphics, then fab graphics
- distance from the reference text to the nearest other footprint body
- horizontal/vertical axis of the footprint and the reference text
- distance from the reference text to other footprint origins, used only to
  narrow the search

It reports a reference when the text is at least the configured ratio closer to
another nearby footprint body than to its owner. The search radius only limits
which other footprints are considered before the body-distance check.

Reference text distance is measured from the text bounding box, not only from
the text anchor point. If the text overlaps a footprint body, the report also
shows the overlap amount.

If a footprint has neither courtyard nor fab graphics, the plugin falls back to
the footprint origin instead of estimating the body from pads.

It also reports references whose axis is clearly different from the footprint:
horizontal footprint with vertical reference text, or vertical footprint with
horizontal reference text. A 180 degree flip is treated as the same axis.

This is meant to catch swapped or mixed-up silkscreen reference positions without
blocking intentional small offsets.

## Install

Copy the `reference_silk_guard` folder to:

```text
%APPDATA%\kicad\10.0\scripting\plugins\
```

Then in KiCad PCB Editor, run:

```text
Tools > External Plugins > Refresh Plugins
```

The action appears as `Reference Silk Guard` in the external plugins menu and
as a toolbar button.

## Suggested settings

- `1.2x`, `20 deg`, and `10.0 mm` for dense keyboard-like boards
- increase the ratio if you see too many false positives
- decrease the axis tolerance if diagonal parts should be ignored more strictly
- increase the search radius if references may be dragged far from their owner
