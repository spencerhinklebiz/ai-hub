# Twin Wave Previz changes

## 0.8.0
- **Design report (PDF)** (Stage tab → Design report (PDF)…): one click saves a PDF of the current stage, ready to send to a rigger or a client. It has two pictures (your current view and one from above), the idea and key numbers, a top plan and front and side elevations drawn to scale on a 10′ grid (masts, guys, bars, cables, fabric, the crowd area, every fixture and every projector with its throw line), the parts list (from the kit, to buy or rent), the checks, a projector table (position, what it hits, throw distance, throw ratio, image width, lumens) and a fixture schedule with profile, DMX address and position. Fixtures you moved in the fixture editor are drawn where you put them and marked "(moved)". If nothing is lit when you make it, the pictures use the Warm wash look. Loads, sag and wind are not calculated, and the report says so.

## 0.7.0
- **Shadows.** Fixture light now stops at solid things: sails, solid walls, the scrim, the booth, riser and stacks, the DJ and the crowd all cast shadows, so a raking flood throws people's shadows across the floor and the booth shadows the floor behind it. Gauze lets light through, and LED tubes cast none. View tab → Shadows turns them off if the laptop slows down. Moving heads redraw their shadows as they move; still fixtures cost nothing once drawn.
- **Built-in looks** (DMX tab → Built-in looks): Warm wash, Mirrored fan, Crowd sweep, Colour chase and Strobe hit, to preview a stage without Lightkey. Each look writes DMX through your patch (same universes, addresses, profiles, inverts and offsets Lightkey would use), and moving heads always move mirrored and in unison. While a look plays, DMX from Lightkey is not shown; Off (Lightkey) shows it again.
- **Smaller AR files.** The same stage is now about a quarter of the size (Light box: 30 MB → 6.8 MB) with nothing visible lost: vertices are shared instead of repeated, walls and scrims bake onto their own grid (smoother, no seams), and numbers are written with only the precision that matters (0.1 mm). Checked with Pixar's own USD library.
- **Pick the lighting for AR.** On the phone page, choose "As on the laptop now" or one of the built-in looks before tapping Open in AR (also in the Phone tab next to Save AR file…). The look is frozen at its best moment with strobes held on, and the laptop goes back to what it was showing.

## 0.6.0
- Ten stages in the round (group "In the round (Dec 11)"): the DJ in the middle, the crowd all round, and the structure wrapped round the outside of the crowd instead of overhead. Nothing hangs over the crowd. Six are for a 60′ × 40′ crowd and four for a 100′ × 60′ crowd: Corolla, Ripple wall, Lantern ring, Twisted fins, Crown, Arcade, Light box, Canyon, Grove and Nautilus. They use your kit and rig plus extras, and the Stage tab lists the parts and what to check for each one. The moving heads stand on 8′-6″ stands round the booth so their beams start above head height. Loads, sag and wind are not calculated.
- Round stages scatter the crowd all round the booth, leaving a clear zone round it, and the camera views (Far, Walk up, Arc) stay inside the crowd instead of passing through the walls.
- Video tab → each projector → "Fabric (canopy or walls)": None, All, Left half or Right half, so two projectors can split the walls between them.

## 0.5.0
- New video source **Round bloom** (Video tab → source): a glowing disc on the scrim that breathes and throws rings outward, the "radial" look from the early renders. It uses the stage's own colours where the stage has them, and otherwise deep amber into magenta. It goes only to projectors aimed at the scrim.
- Phone link (Phone tab → Turn on): scan the QR code with your iPhone on the same Wi-Fi.
  - **Walk it in AR** opens the current stage, full size and lit, in Apple's AR viewer. Walk round the stage and through the crowd. The lighting is frozen at the moment you tap it, and tapping again gets a fresh copy. It opens at full size and can't be pinched smaller. Sails, scrims and gauze show from both sides, and lit surfaces now carry their lighting the right way up (the first build sampled their textures upside down). Every lit fixture shows a glowing lens and its beam, which fades with distance (thin for movers, faint cones for washes), and LED tubes glow. The crowd follows the View tab's Crowd setting. Light on the floor is now in the right place (it was flipped front to back), beams stop at the floor and at the scrim, sails and booth along every edge (wide floods no longer poke through the scrim), and dim colours fade out on the floor instead of looking like dark smudges. "Save AR file…" saves the same file (.usdz) on the laptop.
  - **Live look** streams the running previz to the phone. Drag, or turn the phone, to look around. Buttons jump between spots (front, middle, back, left, right, behind the DJ), and arrows step you 0.5 m. Turning the phone needs the secure link, so Safari warns once about the certificate.

## 0.4.2
- Every DJ table now has a plain black board across the back, so the DJ's legs never show through gaps, under the floating steel front or between the fins.

## 0.4.1
- DJ tables rebuilt. Each one is now a single solid piece with a clean front to project on, and a dark recess at the floor so it sits like a real booth. Oak has a front that leans toward the crowd, clad in tight battens, under a walnut top. Rustic barn wood has stacked boards with black steel corners. Brutalist concrete is one cast mass with a slab jutting over the front and formwork lines across it. Thin folded steel is one white 10 mm sheet on wedge-shaped ends. Wave of fins has 31 white fins whose front edges trace a wave, so projection breaks into slices. Three shade sails wrap a black box.

## 0.4.0
- Ten immersive stages (group "Immersive (Dec 9)") that go over and around the crowd, each with something behind the DJ. Six are for a 60′ × 40′ crowd and four for a 100′ × 60′ crowd: Ribcage, Twisted sky, Halo, Vortex, Cloud ceiling, Breaking wave, Cathedral nave, Manta, Constellation and Dunes. They use your kit and lighting rig plus extras. The Stage tab lists, for each one, what comes from the kit, what to buy or rent, and what to check before building. Masts and guy stakes stay outside the crowd, and fabric over the crowd stays at least 12′ up. Loads, sag and wind are not calculated.
- New stage parts: canopy fabric (stretch membranes and gauze) that fixtures and projectors light, and the crowd area drawn to size.
- Six DJ table designs plus the plain one (View tab → DJ table).
- DJ tables can be projected on: Video tab → each projector → DJ table. Canopy fabric has its own checkbox there too.
- Fixture editor (Patch tab → Edit fixtures in the view, or Edit on any row): click a fixture, then Move (click where it goes) or Aim (click what it points at). Arrows nudge the aim, Option + arrows and `,` `.` nudge the position. Edits are saved per stage and in show files, are marked "edited", and Reset puts them back.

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
