"""Automated cue learning: the assistant goes through every cue itself.

check  (OSC by name) fire each cue, watch for the rig to answer, let go, record ✓ / ✗.
midi   (MIDI-learn)  for each cue, send its note over and over while you click MIDI Learn on
                     that cue in Lightkey; as soon as the rig answers, move on by itself.

How it knows the rig answered, best first:
  sACN   Lightkey's DMX output changed (add an sACN output in Lightkey)
  feedback  Lightkey's MIDI feedback says the cue is lit
  you    no automatic way: it waits for ✓ / ✗ (or Next) from you
The show is paused (director off) while it runs, and restored after.
"""
from __future__ import annotations

import asyncio
import time


class Learner:
    def __init__(self, engine):
        self.e = engine
        self.task: asyncio.Task | None = None
        self.mode = None
        self.rows: list[dict] = []          # {id, name, result, detail}
        self.index = -1
        self.waiting_for_you = False
        self._answer: asyncio.Future | None = None
        self.message = ""

    # ---------------------------------------------------------------- control
    def status(self) -> dict:
        return {"running": self.task is not None and not self.task.done(), "mode": self.mode,
                "index": self.index, "rows": self.rows, "waiting_for_you": self.waiting_for_you,
                "message": self.message, "confirm_by": self.confirm_by()}

    def confirm_by(self) -> str:
        mon = self.e.dmx
        if mon is not None and mon.live:
            return "sACN"
        if self.e.feedback.seen:
            return "feedback"
        return "you"

    def start(self, mode: str, ids: list[str] | None = None) -> None:
        if self.task and not self.task.done():
            return
        cues = [c for c in self.e.profile.cues if c.group.startswith("lk_") and (not ids or c.id in ids)]
        self.mode = mode
        self.rows = [{"id": c.id, "name": c.name, "result": "", "detail": ""} for c in cues]
        self.index = -1
        self.task = asyncio.get_running_loop().create_task(self._run(cues))

    def answer(self, ok: bool | None) -> None:
        """✓ (True), ✗ (False) or Next (None) from the person."""
        if self._answer is not None and not self._answer.done():
            self._answer.set_result(ok)

    def stop(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()

    # ------------------------------------------------------------------- run
    async def _run(self, cues) -> None:
        d = self.e.director
        saved_mode = d.mode
        d.mode = "off"                               # the show stands still while we learn
        self.e.apply(d.cull_all(0))
        try:
            for i, cue in enumerate(cues):
                self.index = i
                row = self.rows[i]
                if self.mode == "midi":
                    await self._learn_midi(cue, row)
                else:
                    await self._check(cue, row)
            self.message = "Done. " + self.summary()
        except asyncio.CancelledError:
            self.message = "Stopped. " + self.summary()
        finally:
            self.waiting_for_you = False
            d.mode = saved_mode
            self.index = -1

    def summary(self) -> str:
        ok = sum(1 for r in self.rows if r["result"] == "works")
        bad = sum(1 for r in self.rows if r["result"] == "no change")
        return f"{ok} work, {bad} did nothing" + (f", {len(self.rows) - ok - bad} unchecked" if ok + bad < len(self.rows) else "")

    async def _settled_snapshot(self):
        await asyncio.sleep(0.4)
        return self.e.dmx.snapshot() if self.e.dmx is not None else {}

    async def _rig_answered(self, cue, base, timeout: float) -> tuple[bool | None, str]:
        """Wait for proof the cue did something. None = no automatic way to tell."""
        by = self.confirm_by()
        t_end = time.monotonic() + timeout
        while time.monotonic() < t_end:
            await asyncio.sleep(0.1)
            if by == "sACN":
                n = self.e.dmx.diff(base, self.e.dmx.snapshot())
                if n:
                    return True, f"{n} DMX channels moved"
            elif by == "feedback" and self.e.feedback.lit.get(cue.id):
                return True, "Lightkey says it's lit"
        if by == "you":
            return None, ""
        return False, "the rig didn't change"

    async def _ask(self, prompt: str) -> bool | None:
        self.waiting_for_you = True
        self.message = prompt
        self._answer = asyncio.get_running_loop().create_future()
        try:
            return await self._answer
        finally:
            self.waiting_for_you = False

    async def _check(self, cue, row) -> None:
        self.message = f"Testing {cue.name}…"
        base = await self._settled_snapshot()
        self.e.router.fire(cue, "auto-check")
        ok, detail = await self._rig_answered(cue, base, 1.5)
        if ok is None:
            ok = await self._ask(f"Is {cue.name} on? ✓ / ✗")
            detail = "you said so" if ok else "you said no"
        self.e.router.release(cue, "auto-check")
        row["result"] = "works" if ok else "no change"
        row["detail"] = detail
        await asyncio.sleep(0.5)

    async def _learn_midi(self, cue, row) -> None:
        """Keep sending the cue's note while the person clicks MIDI Learn in Lightkey."""
        self.message = (f"In Lightkey: control-click “{cue.name}” → External Control → MIDI Learn. "
                        f"The assistant is sending its note now.")
        base = await self._settled_snapshot()
        by = self.confirm_by()
        self._answer = asyncio.get_running_loop().create_future()
        self.waiting_for_you = by == "you"
        learned, detail = False, ""
        sends = 0
        while not self._answer.done():
            self.e.router.fire(cue, "auto-learn", force_midi=True)
            await asyncio.sleep(0.25)
            # look while the note is still held: a piano cue goes dark the moment it's let go
            n = self.e.dmx.diff(base, self.e.dmx.snapshot()) if by == "sACN" else 0
            self.e.router.release(cue, "auto-learn", force_midi=True)
            sends += 1
            if n:
                learned, detail = True, f"learned: {n} DMX channels answered"
                break
            await asyncio.sleep(0.35)
            if by == "feedback" and self.e.feedback.lit.get(cue.id) is not None:
                learned, detail = True, "learned: Lightkey answered"
                break
            if sends > 200:                       # ~2 minutes: give up on this one
                detail = "skipped (no answer)"
                break
        if self._answer.done():
            ans = self._answer.result()
            learned = ans is not False
            detail = "you moved on" if ans is None else ("you said so" if ans else "skipped")
        self.waiting_for_you = False
        # a toggle cue may have been left on by an odd number of sends: put the rig back
        if learned and by == "sACN" and self.e.dmx.diff(base, self.e.dmx.snapshot()):
            self.e.router.fire(cue, "auto-learn: reset", force_midi=True)
            await asyncio.sleep(0.2)
            self.e.router.release(cue, "auto-learn: reset", force_midi=True)
        row["result"] = "works" if learned else "no change"
        row["detail"] = detail
        await asyncio.sleep(0.3)
