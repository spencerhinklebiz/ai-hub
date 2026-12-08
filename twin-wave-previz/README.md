# Twin Wave Previz

A desktop pre-viz app (Electron, three.js and Node) for the Twin Wave rigs. It loads the 44 stages from `data/previz_stages.json`, lets you walk, fly or orbit at human scale, takes live DMX from Lightkey (Art-Net or sACN), and puts live Resolume video on the scrim and sails.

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

## Resolume

Output one 3840×2160 canvas, split as a 2×2 video wall: P1 top-left, P2 top-right, P3 bottom-left. You can change the layout in the Video tab.

- **Syphon**: in Resolume, turn on Syphon output. In the previz's **Video** tab, pick the server; press refresh if it doesn't appear.
- **NDI**: run NDI Virtual Input and pick it as a camera.

**File › Export Masks** writes a 1920×1080 mask for each projector plus a canvas template you can use in Resolume's Advanced Output.

## Not verified yet

- Fixture profiles, the patch, and Lightkey's Art-Net numbering.
- Projector lumens: assumed 7000 for the G6900 and 3500 for the short throws. Throw ratios are fitted, not measured.
- Syphon has not been tested on a Mac yet.
- M1 frame rate has not been measured.
- Brightness is relative, not calibrated to lux.
- Fixture light is not shadowed by the sails.
- The laser is not drawn.
