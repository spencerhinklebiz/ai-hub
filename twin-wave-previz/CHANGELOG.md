# Twin Wave Previz changes

## 0.3.5
- Steer projectors (Video tab → each projector → Steer): correct where a projector really hangs (right, up, upstage, in inches) and how it's aimed (pan, tilt, roll, in degrees, on top of the automatic aim). "Steer with keys" lets you nudge it while watching the image move. "Look through" puts your view at the projector. Saved per stage and in show files; masks export with the corrections.

## 0.3.4
- Beams now stop at the DJ, the booth, the riser and the speaker stacks instead of passing through them. In the Warehouse background they also stop at the walls and roof. (They still pass through trees and dunes.)

## 0.3.3
- The DJ figure no longer glows bright white: it's a soft grey that your lights still show up on. "DJ glow" in the View tab sets how much it glows on its own.
- Backgrounds (View tab → Background): Forest, Desert, Warehouse and Beach, as simple 3D surroundings at night that your fixtures and projectors light. "Background level" sets the moonlight on them.
- 360° photo backdrop: load any equirectangular panorama (twice as wide as tall) as the sky. It's remembered between sessions. Fixtures don't light it.

## 0.3.2
- Switching stages keeps your view: same spot relative to the DJ, looking the same way. A moving view keeps moving.
- New views: Walk up left and Walk up right (30° off centre, toward the DJ and back). Also in the Record tab.
- Walk up, Drift and Arc now go back and forth until you drag, walk or pick another view, instead of stopping at the end.
- Fixed: the Cancel bar for placing fixtures showed when nothing was being placed.

## 0.3.1
- DMX now runs in its own process and goes straight to the 3D view, so connecting Syphon (or anything else that keeps the app busy) can no longer stop it. If that process ever stops, it restarts by itself.

## 0.3.0
- Import from Lightkey (⌘I): reads a `.lightkeyproj` (names, addresses, full fixture types) or Lightkey's exported address list (`.tsv`). Lightkey's 2D layout is ignored.
- Each stage pairs its own fixtures with your Lightkey fixtures by family; spare stage fixtures go dark.
- Lightkey fixtures with no spot on a stage can be placed by clicking in the 3D view, saved per stage.
- Hue and saturation channels are supported.

## 0.2.0
- Check for Updates: in the app menu, the Help menu and the View tab, plus a quiet check when the app opens. The installed app downloads the new installer from GitHub Releases; a copy run from source pulls the new code and restarts.
- Three-view recording: the Record tab saves three separate video files at once (any three of your own view and the camera presets), each with the same song from a Mac audio input such as BlackHole or an audio interface. Files are written to disk while recording.

## 0.1.0
- First build: 44 stages, walk, fly and orbit, Lightkey DMX over Art-Net and sACN, Resolume video by Syphon, NDI or file on the scrim and sails, editable fixture types and patch, projector mask export.
