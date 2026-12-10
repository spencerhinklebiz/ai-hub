# Crowd × Cosmos

An experimental show platform: the audience's phones and the real sky become the instrument.
Plus **Earth feeds**, six art pieces driven by live data about the planet.

## Run it

```bash
cd crowd-cosmos
npm install
npm start            # prints the phone, screen, control and replay links
```

- **Phones** open the join link (or scan the QR code on the big screen).
- **Big screen** opens `/screen`. Press `f` for full screen and `h` to hide the labels. Click "Sound on" for the sky, chant and heartbeat audio.
- **Operator** opens the control link the server prints (`/control?key=…`). It switches modes, sets the venue for the real sky and picks the chant key.
- **No phones yet?** Run `node tools/sim.js 80` in a second terminal for a rehearsal crowd. Or open `/screen?demo=80` for a self-contained demo that cycles through every mode.

### Phones need HTTPS for the mic, camera and tilt

Tapping works over plain `http://`. Hum, heartbeat and tilt need a secure link. Either:

1. Run `tools/make-cert.sh`, then `HTTPS=1 npm start`. Phones warn once about the certificate; tap through.
2. Or put a tunnel with a real certificate in front of the server (for example `cloudflared tunnel --url http://localhost:8080`). Then start with `PUBLIC_URL=https://<tunnel-host> npm start` so the QR code points at the tunnel.

## Modes

| Mode | What the crowd does | What happens |
|---|---|---|
| `crowd` | tilt, shake, tap | Everyone's tilt steers a flow field, shaking speeds it up, and taps send ripples |
| `sky` | tap | The real planets right now, as a chart wheel of light and a drone choir; aspects ring bells |
| `heart` | fingertip over the camera | The room beats at the median pulse; each heart glows at its spot |
| `constellations` | tap together with neighbours | 3+ nearby phones tapping inside 0.3 s are joined into a named constellation |
| `moon` | shake | Moon phase, planetary hour and what's above the venue set the palette; energy stirs it |
| `chant` | hum | Every hum is snapped to one scale (D minor pentatonic by default) and sung back as a choir |
| `signs` | add birthday | The screen walks through the signs in the room; your phone lights up when yours comes up |
| `lights` | nothing: hold the phone up | The screen shows every phone as a dot in the room, lit by the light desk |
| `words` | send a word | Approved texts form a word cloud; words sent more often grow |

`/replay` turns any recorded night into a poster ("the shape of the night") and a time-lapse you can save as video.
Recordings hold crowd totals once a second, never phone ids. They live in `recordings/`, and a new file starts after the room has been empty for 30 minutes.

### Screen URL options

`?demo=N` simulated crowd · `?mode=sky` lock a mode · `?ui=0` no labels · `?lat=&lon=&venue=` sky location ·
`?time=2026-12-24T06:00:00Z` sky at a given moment · `?speed=86400` sky time-lapse (a day per second; `[` and `]` change it live).

## Send the crowd to Resolume or Lightkey (OSC)

```bash
OSC=127.0.0.1:7000 npm start
```

The server sends 0–1 floats about 10 times a second: `/crowd/energy`, `/crowd/count`, `/crowd/tilt/x`, `/crowd/tilt/y`, `/crowd/bpm` (bpm/200) and `/crowd/voices`. Map them in Resolume's OSC shortcuts.

## Phones as lights

Every phone that joins becomes one light. The light desk sends cues ("wave from the front", "rings from the stage", "write HELLO across the crowd"). Each phone works out its own colour from the cue, its spot in the room and a clock shared with the server, so 1,000 phones stay in step without the server sending 1,000 colours.

| Page | What it's for |
|---|---|
| `/lights?key=…` | The light desk: effects, blackout, votes, golden ticket, duets, show files, camera mapping, keepsake posters |
| `/texts?key=…` | Texts from the crowd: review queue, routes, resend, say something yourself |
| `/sections?key=…` | Printable QR codes, one per section of the room, so each phone knows roughly where it is |
| `/mapper?key=…` | Stage camera mapping: phones blink their ID, the camera finds each one in the room |
| `/beacon?key=…` | Plays a near-silent timecode through the PA so phones keep time when wifi is bad |

**Ideas included:** Lightkey fixture (Art-Net/sACN), camera mapping, section QR codes, PA timecode, waves and chases, phone torch on the drop, lighter mode, speaker swarm (each phone plays a note for its spot), golden ticket, crowd votes, duets with a stranger across the room, and a keepsake poster with an optional mailing-list signup.

### Lightkey: the crowd as a pixel fixture

The server listens for Art-Net (port 6454, on by default) and answers ArtPoll, so Lightkey can discover it.

- **Patch:** add a generic RGB pixel matrix, 16 × 9 pixels, 3 channels each, on universe 0. Pixel 1 is front left (nearest the stage, audience's left). Pixels run row by row towards the back.
- **Go live:** press **Live from Lightkey** on the light desk. Each phone takes the colour of the pixel under its spot.
- **Settings:** `PIXELS=24x12` changes the grid. `ARTNET_UNIVERSE=0` sets the Art-Net universe. `SACN=1` also listens for sACN, and `SACN_UNIVERSE=1` sets its universe. `ARTNET=0` turns Art-Net off.

### Safety

- Strobes are capped at 3 flashes a second. Each phone also checks this itself.
- Duet blinks are capped at 2 a second.
- Anyone can tick **Calm lights**. Strobes then become slow fades and the torch stays off.
- The torch works only on Android Chrome. iPhones don't allow it.

### Show files

Put timed cue lists in `shows/` (see `shows/demo.json`) and play them from the light desk. Phones also keep the show file they were sent, so they carry on if wifi drops.

## Texts from the crowd

People can send a word or a sentence in two ways:

- the **Send a word** button on their phone
- an SMS

The crew approves each message on `/texts` before it goes anywhere, unless `TEXT_MODE=auto` is set. Each message can be routed to any of:

| Route | What happens |
|---|---|
| `screen` | A card on the big screen |
| `cloud` | Its words join the word cloud (`words` mode) |
| `crowd` | The phones write it across the room (short words letter by letter) |
| `phones` | A banner on every phone |
| `color` | The room pulses in the message's mood colour |
| `osc` | `/text/message`, `/text/mood`, `/text/color`, then `/text/word` once per word |

Ways in and out:

- **SMS (Twilio):** set the number's webhook to `POST https://<your host>/sms`. Set `TWILIO_AUTH_TOKEN` and `PUBLIC_URL` so the server can check that requests really come from Twilio.
- **Any other tool:** `POST /api/text?key=…` with JSON `{"text": "…"}`.
- **Feed out:** `GET /api/texts/stream?key=…` is a live feed of approved messages (Server-Sent Events), for TouchDesigner, Resolume scripts or anything else.

Filtering:

- Links, @handles, emails and phone numbers are refused.
- A built-in word filter catches the obvious. Add your own words, one per line, to `blocklist.txt`.
- Each sender can send one message every 8 seconds, and 12 in total.
- Phone numbers are never stored, only a salted fingerprint.

### Signups

Set `SIGNUPS=1` and the keepsake poster offers a mailing-list signup. Addresses are appended to `signups/signups.csv`. That file is kept out of git. Decide how long you keep it and say so on the night.

## Earth feeds

Open `/earth/`. Each piece reads public data in the viewer's browser:

| Piece | Feed |
|---|---|
| Planet weather | Open-Meteo current wind and temperature, world grid, hourly |
| Quake drums | USGS earthquakes, last 24 hours as a 64-second drum loop; new quakes hit live |
| Market tides | Coinbase (or Kraken) live trades for BTC, ETH, SOL |
| Solar wind aurora | NOAA SWPC Kp index, solar wind speed, density and Bz |
| Flight flock | airplanes.live / adsb.lol aircraft near `?lat=&lon=` (default Los Angeles) |
| Pulse of the wiki | Wikimedia EventStreams, every Wikipedia edit |

If a feed can't be reached, the piece runs a simulation and its badge says "Simulated". `?sim=1` forces that.

## Check it

```bash
npm test                     # ephemeris against published sky events, pitch and pulse detection, crowd engine, hub, recording
node tools/shoot.js shots    # renders every mode and Earth piece in Chromium, fails on any page error
```

Environment variables: `PORT` (8080), `HOST`, `PUBLIC_URL`, `CONTROL_KEY`, `OSC`, `VENUE_LAT`, `VENUE_LON`, `VENUE_NAME`, `HTTPS=1`, `RECORD=0`, `RECORDINGS_DIR`.
