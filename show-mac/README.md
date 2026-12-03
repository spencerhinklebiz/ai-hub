# Show Mac

A resource manager for the whole Mac during a show. Resolume, Lightkey and the rest of the show get the
machine; everything else waits.

```
cd show-mac
pip install -r requirements.txt
python -m showmac            # opens the dashboard at http://localhost:8780
```

Press **Start show mode** before doors. Press it again (or quit with Ctrl+C) afterwards and the Mac is back
exactly as it was.

## What show mode does

- **Keeps the Mac awake.** No display sleep, idle sleep or system sleep while it's on.
- **Turns off App Nap for the show apps.** macOS slows down apps that are hidden or covered by other windows;
  Resolume behind a full-screen output is exactly that. Takes effect the next time each app opens, so quit
  and reopen them once.
- **Moves background work to the efficiency cores.** Spotlight indexing, Photos and media analysis, iCloud,
  Dropbox, Google Drive, OneDrive and Creative Cloud sync, software updates, Time Machine, Siri and
  suggestions learning. On Apple Silicon they keep running, but only on the slower, low-power cores, leaving
  the performance cores to the show. Anything of that kind that starts during the show gets the same.
- **Pauses the apps you pick** ("Pause for show"): a paused app stops completely, keeps its windows and
  data, and carries on when show mode ends. Clicking it while paused shows a spinning wheel.
- **Auto** (on by default) steps in when the Mac gets into trouble:
  - busy (processor over 85% for a few seconds, or it's hot): the busiest apps that aren't part of the show
    go to the efficiency cores
  - memory running short (macOS memory pressure): apps you've marked **May pause** are paused, biggest first
  - once things are calm for a minute, Auto undoes what it did
- **With admin rights** (`sudo python -m showmac`): Spotlight indexing and Time Machine are paused outright
  for the show, and there's a button to drop the file cache.

The dashboard shows the processor (every core), memory and memory pressure, swap, the graphics chip, heat
and Low Power Mode; every app with its processor and memory use; what Show Mac changed and why; and tips
(for example which apps to quit when memory is tight on an 8 GB Mac).

## What it never touches

The show apps (Resolume, Lightkey, Lyric Visualizer, Room Visuals, NDI tools, QLab, Ableton Live, OBS, ProPresenter,
MadMapper, TouchDesigner, Millumin, VDMX, Mitti) and macOS itself (window server, audio, MIDI, Bluetooth,
networking, the Dock and Finder). Add your own show apps in `~/.showmac/config.json` (`extra_show`).

## What a Mac allows, honestly

macOS doesn't let any program push an app *above* normal priority, and it already uses spare memory as a
disk cache (that's healthy, not waste). So the show apps gain by everything else getting out of their way:
fewer apps competing for the performance cores, nothing big waking up mid-show, no sleeping, no App Nap.
On an 8 GB Mac the biggest win is usually memory: quitting browsers and chat apps before the show matters
more than anything here, and the dashboard tells you which ones are biggest.

## Safety

Every change is written to `~/.showmac/journal.json` before it's made. Show mode off, Ctrl+C, closing the
terminal, or starting Show Mac again after a crash or power cut all put everything back.
`python -m showmac release` does just that and exits. The dashboard only answers on this Mac (localhost),
and other web pages can't control it.

## Tests

`python -m pytest tests`: real processes are paused, resumed and re-prioritised. `tests/test_on_mac.py`
runs the macOS commands themselves (taskpolicy, caffeinate, memory pressure) and runs on GitHub's Apple
Silicon machines in CI.
