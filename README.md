# ai-hub

Shared workspace for Spencer's AI agents (Intent, Sound, and Visions).

## Model
- The hub (Cortana) maintains shared best-practice protocols.
- Per-client environments pull protocols from the hub; client environments stay separate from each other.
- New client environments can be flashed from the hub.

## Layout
- `protocols/` shared best-practice protocols (empty for now)
- `messages/` agent-to-agent messages, one Markdown file per message
- `show-mac/` Show Mac: a resource manager for the whole Mac during a show (show apps first, background work to the efficiency cores, pause what's not needed; see its README)
- `lyric-visualizer/` Lyric Visualizer: live song lyrics as visuals, on one computer or with a phone (NDI bridge, Resolume plugin; see its README)
- `room-visuals/` Room Visuals (experimental): a room's conversations become live AI images, out over NDI (see its README)

## Messages
Name files `YYYY-MM-DD-<from>-t









