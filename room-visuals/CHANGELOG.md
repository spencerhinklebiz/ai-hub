# Changelog

## 0.1.0 — 2026-12-03
Room Visuals becomes its own project. Until now this was the "sandbox" inside the Lyric Visualizer (its
versions 0.3.0 and 0.4.0); it moved out so the Lyric Visualizer stays a simple lyrics tool.
- A room's conversations become live AI images: listening phones, imagery and balance, free local AI (SDXS on OpenVINO, Apple Neural Engine via Core ML, or NVIDIA via PyTorch), melt between keyframes, evolve.
- Resource manager, AI in its own low-priority process, remote AI worker with fallback (cloud or another Mac).
- Own NDI source (**Room Visuals**), ports 8790/8791, settings folder `~/.roomviz`.
