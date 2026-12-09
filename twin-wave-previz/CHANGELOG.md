# Twin Wave Previz changes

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
