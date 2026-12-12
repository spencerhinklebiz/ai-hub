# Twin Wave Previz

A desktop pre-viz app (Electron, three.js and Node) for the Twin Wave rigs. It loads the 64 stages from `data/previz_stages.json`, lets you walk, fly or orbit at human scale, takes live DMX from Lightkey (Art-Net or sACN), and puts live Resolume video on the scrim and sails.

## Run it on the Mac (Apple silicon)

```
cd twin-wave-previz
npm install
npm start          # run from source
npm run dist       # build dist/Twin Wave Previz-*.dmg (unsigned)
npm test           # unit tests
```

The first time it runs, macOS asks for Local Network access (needed for DMX) and for Camera access (needed only for NDI). Allow both.

## Lightkey

Lightkey drives every light. The app has no faders or cues of its own.

- **sACN** (recommended when Lightkey and the previz run on the same Mac): in Lightkey, output sACN on universe 1 (and on more universes if the patch needs them). In the previz's **DMX in** tab, turn sACN on.
- **Art-Net**: output Art-Net to 127.0.0.1 or the Mac's address. Lightkey's numbering is not confirmed: if every fixture is one universe off, change **Art-Net numbering** in the DMX in tab.

Addresses are in the **Patch** tab, and fixture types are in the **Fixture types** tab. All the built-in profiles are drafts marked unverified. Replace them with the real channel lists once you have them.

### Import your Lightkey show

**File → Import from Lightkey…** (⌘I) reads either file Lightkey gives you:

- **The project file (`.lightkeyproj`)**: names, addresses and the full channel list of every fixture type. The types land in the Fixture types tab marked verified.
- **The exported address list (`.tsv`)**: names and addresses only. Types are made as drafts sized to the channel count, so check their channels.

Lightkey's 2D stage layout is never read. Your layout there can be in any order (for example, sorted for position-based chases); the previz does not compare it with its own stages.

What happens on import:

- **Pairing:** each Lightkey fixture is paired with a stage fixture of the same family (mover, flood, tube 4′, tube 8′, par, uplight), in order. Every stage is paired on its own, because the same name ("Air tube 1") is a different spot on different stages.
- **Dark fixtures:** stage fixtures with no Lightkey fixture left over are shown dark.
- **Not on this stage:** Lightkey fixtures with no spot on the current stage are listed in the Patch tab. Press **Place…** and click in the 3D view: movers need one click; other fixtures need the spot, then the aim point; tubes need one end, then the direction. Escape cancels. Placed fixtures are saved per stage and can be moved or removed.
- **Changing a pairing:** use the Lightkey column in the Patch tab. Editing an address by hand unlinks that row.
- **Importing again** keeps your hand-made pairings and pairs only what is new.

## Resolume

Output one 3840×2160 canvas, split as a 2×2 video wall: P1 top-left, P2 top-right, P3 bottom-left. You can change the layout in the Video tab.

- **Syphon**: in Resolume, turn on Syphon output. In the previz's **Video** tab, pick the server; press refresh if it doesn't appear.
- **NDI**: run NDI Virtual Input and pick it as a camera.

**File › Export Masks** writes a 1920×1080 mask for each projector plus a canvas template you can use in Resolume's Advanced Output.

## Round bloom

Video tab → source → **Round bloom (on the scrim)**: a glowing round bloom that breathes and throws rings outward. It goes to every projector aimed at the scrim; the others stay dark. Use it to judge the scrim without Resolume running.

## Steering projectors

The stage file gives each projector's position, and the app aims it at its surfaces automatically. To match the real rig, open the **Video** tab and use **Steer** under each projector:

- **right / up / upstage** (inches): move it to where it really hangs. Upstage is away from the crowd.
- **pan right / tilt up / roll** (degrees): turn it from the automatic aim.
- **Steer with keys**: arrows aim it (0.1° a press), Option + arrows move it (1″), `,` and `.` move it downstage and upstage, `[` and `]` roll it. Hold Shift for bigger steps (1° or 6″). Esc or Enter when done.
- **Look through**: your view jumps to the projector, looking where it looks.
- **Reset** puts it back as the stage file has it.

Corrections are saved for each stage, go into show files, and are used when you export masks.

## Editing fixtures

In the **Patch** tab, click **Edit fixtures in the view** (or **Edit** on a fixture's row). Then click any fixture in the 3D view to pick it.

- **Move**, then click where it goes: a bar, post, fabric, the riser or the floor. It keeps pointing the same way.
- **Aim**, then click what it points at. For tubes, click where the far end points. Moving heads only move, because Lightkey's pan and tilt aim them.
- **Keys:** arrows turn the aim (0.5° a press, Shift 5°). Option + arrows move it right/left and up/down (1″, Shift 6″). `,` and `.` move it downstage and upstage. Delete puts this fixture back as designed. Esc when done.

Edits are saved for each stage and go into show files; the stage file itself isn't changed. **Reset … edited** in the Patch tab puts a whole stage back.

## Immersive stages

The group **Immersive (Dec 9)** holds ten designs that go over and around the crowd. They're made by `tools/immersive_stages.py`. Run `python3 tools/immersive_stages.py` from this folder to rebuild them. It checks every design and refuses to write if a mast or guy stake lands in the crowd, if fabric over the crowd is below 12′, if the scrim stands in front of the DJ, or if nothing is behind the DJ.

The **Stage** tab lists the parts for each design: what comes from the kit, what to buy or rent, and what to check. Masts, cables and anchors are **not engineered**: loads, sag and wind need a rigger. Spandex triangles are drawn at their nominal size. Custom sails and canopies are drawn to the shape the design needs.

## Stages in the round

The group **In the round (Dec 11)** holds ten designs with the DJ in the middle and the crowd all round, closed in by structure round the outside instead of overhead. They're made by `tools/round_stages.py` (it builds on `tools/immersive_stages.py`). Run `python3 tools/round_stages.py` from this folder to rebuild them. It refuses to write if a mast or guy stake lands in the crowd, if any fabric, cable or scrim is over the crowd, if a fixture stands in the crowd (the clear zone round the booth is allowed), if the walls leave any of the eight compass directions round the crowd open, or if the full owned rig isn't used.

The scrim, where a design has one, stands at the edge behind the booth. The two short-throw projectors stand in the clear zone round the booth and throw over the crowd's heads at the walls on the far side.

## Design report

Stage tab → **Design report (PDF)…** saves a PDF of the current stage for a rigger or a client: two pictures, the idea and key numbers, a top plan and front and side elevations to scale (10′ grid), the parts list and checks, a projector table with throw distances, and a fixture schedule with DMX addresses. It needs the desktop app (the browser build can't print to PDF). Throw distance is measured along each projector's lens axis to the first surface it hits.

## Backgrounds

In the **View** tab, under **Background**:

- **Surroundings:** Forest, Desert, Warehouse or Beach. These are simple 3D scenery at night, kept clear of the stage, the crowd and the camera paths. Your fixtures and projectors light them. **Background level** is the moonlight on them.
- **360° photo:** load an equirectangular panorama (a JPG or PNG twice as wide as it is tall; free ones are on sites such as Poly Haven). It replaces the sky and is a flat backdrop, so fixtures don't light it. **Photo level** sets its brightness. You can use a photo with any surroundings.

## Recording three views

Open the **Record** tab, or press **● Record** in the top bar.

1. Pick three views. Use "My view" (follows you as you walk or fly) or any of the camera presets; Drift, Walk-up and Arc keep moving back and forth for the whole song.
2. Pick the audio input that carries the song:
   - To record what the DJ software or Resolume plays on this Mac, install a loopback such as BlackHole 2ch, send the audio to it, and choose it here.
   - An audio interface input works too.
3. Press **Start recording**. Lightkey drives the lights live as usual.

You get three video files in the chosen folder (default: Movies/Twin Wave Previz). All three start on the same frame with the same audio, so they line up in an editor. The Record tab shows the file format and the frame rate actually reached.

## Phone (AR and live look)

Phone tab → **Turn on**, then scan the QR code with the iPhone camera. The phone and the laptop must be on the same Wi-Fi. The first time, macOS asks whether to allow incoming connections; choose Allow.

- **Walk it in AR:** tap the AR button. The stage opens full size in Apple's AR viewer, centred on the crowd. Put it on an open floor and walk round it. It's a snapshot: lights and video are frozen as they were when you tapped. Tap again for a new one. On the Mac it takes a while to build (about 30 s in testing on Linux).
- **Live look:** the running previz, streamed to the phone. Drag to look around, or tap **Turn to look** and move the phone. **Face stage** resets which way is forward. The spot buttons jump between places, and the arrows step 0.5 m.
- Turning the phone needs the secure link (https, port 8643). Safari warns once because the certificate is made by the app: tap Show Details → visit this website.
- Turn on House lights if the stage looks too dark in AR.

## Updates

Use **Check for Updates** in the app menu, the Help menu, or the View tab. The app also checks quietly at start-up and shows a pill in the top bar when there's an update.

- **Installed app:** reads GitHub Releases, downloads the new installer to Downloads, checks it and opens it. Drag the app onto Applications and choose Replace. The first time you open it, right-click › Open, because the app is not signed by Apple. Your patch and settings are kept.
- **Running from source:** pulls the new commits on your branch, runs npm install if needed, and restarts.

To make a release:
1. Bump `version` in package.json.
2. Add a section to CHANGELOG.md.
3. Push a tag `twin-wave-previz-v<version>`. The GitHub Actions job builds the installer on a Mac and publishes it.

## Not verified yet

- Fixture profiles, the patch, and Lightkey's Art-Net numbering.
- **Lightkey import:** read from one real project file only.
  - Shutter settings are read as 0 = closed, 1 = open, 2 and up = strobe. This is inferred.
  - A custom channel named "Color" is treated as hue and "Saturation" as saturation. This is inferred.
  - Other custom channels (such as "Mode") are ignored.
- Projector lumens: assumed 7000 for the G6900 and 3500 for the short throws. Throw ratios are fitted, not measured.
- Syphon has not been tested on a Mac yet.
- M1 frame rate has not been measured.
- Brightness is relative, not calibrated to lux.
- Shadows: drawn per fixture at 256 × 256, so small things (cables, fixture bodies) don't cast them, and very wide floods (over 150°) are unshadowed at their edges. The frame rate with shadows on hasn't been measured on the M1.
- Built-in looks are written for the default profiles' behaviour; a fixture with an unusual profile may show a different colour or aim than intended.
- **Immersive and in-the-round stages:** none of the structure is engineered (mast and cable loads, sag, anchors, wind). Fabric sizes for custom canopies are estimates from the 3D shape.
- Design report: checked as PDFs made on Linux, not yet on the Mac. The drawings show positions only; nothing in them is engineered.
- The laser is not drawn.
- **Three-view recording on the M1:**
  - The speed hasn't been measured: it draws three views every frame.
  - It hasn't been confirmed that macOS gives H.264 + AAC files. This Linux build only offers H.264 + Opus, which QuickTime may not play.
- **Phone link:** tested only with a desktop browser and a phone emulator on Linux, not on an iPhone.
  - It hasn't been confirmed that the AR viewer opens the file over plain http on the local network.
  - It hasn't been confirmed that Safari allows turning the phone to look after you accept the app's own certificate.
  - Frame rate of the live look and the time to build the AR file on the M1 haven't been measured.
  - It hasn't been seen whether the AR viewer keeps the 30 m stage at full size (the link asks it to turn off pinch-to-scale).
- **Release build:** the release job hasn't run yet, so the first tag will show whether the Mac installer builds (node-syphon is a native module).
