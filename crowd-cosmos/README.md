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
