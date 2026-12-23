"""Solomon's voice: a natural Edge neural voice, clean (no effects), level and click-free.

Used by the desktop app and the HUD (/v1/solomon/speak). The voice is chosen in the
HUD's settings from VOICES and kept in the desktop settings file (desktop.json,
"voice"); SOLOMON_VOICE sets the default. Needs internet; the desktop app falls back
to the offline system voice without it.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import threading

import numpy as np

from solomon.core.paths import get_config_dir

# Checked with `edge-tts --list-voices` on 2026-12-22 (en-GB Ryan and Sonia are gone).
VOICES = {
    "en-US-AndrewNeural": "Andrew — American, warm",
    "en-US-BrianNeural": "Brian — American, relaxed",
    "en-US-AvaNeural": "Ava — American, bright",
    "en-US-EmmaNeural": "Emma — American, clear",
    "en-GB-OliverNeural": "Oliver — British",
    "en-GB-HollieNeural": "Hollie — British",
}
DEFAULT_VOICE = os.environ.get("SOLOMON_VOICE", "") or "en-US-AndrewNeural"
RATE = os.environ.get("SOLOMON_RATE", "+0%")
SETTINGS = get_config_dir() / "desktop.json"
PEAK = 0.89  # -1 dBFS: loud enough, never clipping
FADE_IN_S, FADE_OUT_S = 0.004, 0.012  # no pop where a sentence starts or ends
LEAD_S, TAIL_S = 0.03, 0.16  # silence kept around a sentence: sentences flow

_CACHE: dict[str, object] = {"mtime": None, "voice": DEFAULT_VOICE}


def chosen() -> str:
    """The voice picked in the HUD; an unknown or old one (the old effect voice,
    stored as "") is the default."""
    try:
        mtime = SETTINGS.stat().st_mtime
    except OSError:
        return DEFAULT_VOICE
    if mtime != _CACHE["mtime"]:
        try:
            voice = json.loads(SETTINGS.read_text(encoding="utf-8")).get("voice", "")
        except (OSError, ValueError):
            voice = ""
        _CACHE.update(mtime=mtime, voice=voice if voice in VOICES else DEFAULT_VOICE)
    return str(_CACHE["voice"])


def choose(voice: str) -> None:
    """Keep ``voice`` (one of VOICES) as Solomon's voice, for the HUD and the desktop app."""
    if voice not in VOICES:
        raise ValueError(f"unknown voice {voice!r}")
    try:
        s = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    s["voice"] = voice
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(s, indent=1), encoding="utf-8")


def clean(audio: np.ndarray, sr: int) -> np.ndarray:
    """Mono, trimmed to a short lead and tail, peak-limited to PEAK, with fades so
    sentence edges never click."""
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = x.astype(np.float32)
    loud = np.flatnonzero(np.abs(x) > 0.01)
    if len(loud):
        a = max(0, loud[0] - int(LEAD_S * sr))
        b = min(len(x), loud[-1] + int(TAIL_S * sr))
        x = x[a:b].copy()
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    if peak > PEAK:
        x *= PEAK / peak
    n_in, n_out = min(len(x), int(FADE_IN_S * sr)), min(len(x), int(FADE_OUT_S * sr))
    if n_in:
        x[:n_in] *= np.linspace(0.0, 1.0, n_in, dtype=np.float32)
    if n_out:
        x[-n_out:] *= np.linspace(1.0, 0.0, n_out, dtype=np.float32)
    return x


def to_rate(audio: np.ndarray, sr: int, rate: int) -> tuple[np.ndarray, int]:
    """*audio* at the output device's own *rate*, when that is a whole multiple of
    its own (the voice's 24 kHz on 48 kHz speakers): played at its own rate, the
    sound system converts it block by block as it plays, one place a crackle comes
    from. Any other pair is returned as it is, for the sound system to convert."""
    up = rate // sr if sr else 0
    if up < 2 or up * sr != rate or not len(audio):
        return audio, sr
    half = 16 * up  # a windowed-sinc low-pass just under the voice's own top
    n = np.arange(-half, half + 1)
    taps = (np.sinc(n / up * 0.92) * 0.92 * np.hanning(len(n))).astype(np.float32)
    wide = np.zeros(len(audio) * up, np.float32)
    wide[::up] = audio
    return np.convolve(wide, taps, mode="same").astype(np.float32), rate


def warm() -> None:
    """Import the voice libraries in the background so the first reply isn't late."""

    def load() -> None:
        import edge_tts  # noqa: F401
        import soundfile  # noqa: F401

    threading.Thread(target=load, name="solomon-voice-warm", daemon=True).start()


# The longest wait for the next piece of a sentence's sound: past it the offline
# voice speaks, instead of Solomon sitting silent on a dead connection. Per piece,
# not for the whole sentence: a long sentence takes longer than this to arrive,
# and timing the whole of it switched Solomon to the Mac's voice mid-answer in
# every run on 2026-12-22.
SYNTH_TIMEOUT_S = 4.0


def synth(text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio, sample rate). Needs internet (Edge TTS);
    TimeoutError when it goes quiet for SYNTH_TIMEOUT_S."""
    import edge_tts
    import soundfile as sf

    name = voice or chosen()

    async def grab() -> bytes:
        buf = b""
        pieces = edge_tts.Communicate(text, name, rate=RATE).stream().__aiter__()
        while True:
            try:
                chunk = await asyncio.wait_for(pieces.__anext__(), SYNTH_TIMEOUT_S)
            except StopAsyncIteration:
                return buf
            if chunk["type"] == "audio":
                buf += chunk["data"]

    raw = asyncio.run(grab())
    data, sr = sf.read(io.BytesIO(raw), dtype="float32")
    return clean(data, sr), sr


def teach_voice_id(name: str | None = None) -> bool:
    """With Voice ID on, keep a print of Solomon's own voice (the chosen one), so its
    voice coming back through the mic is never taken for the owner's. Once per
    voice; True when the print is there."""
    from solomon import voice_id

    name = name or chosen()
    if not voice_id.active():
        return False
    if voice_id.not_owner_known(name):
        return True
    try:
        clips = []
        for line in ("Click that button now, yes or no?", "Solomon online. Done, sir."):
            audio, sr = synth(line, name)
            at = np.arange(0, len(audio), sr / voice_id.SR)
            clips.append(np.interp(at, np.arange(len(audio)), audio).astype(np.float32))
        voice_id.learn_not_owner(name, clips)
        return True
    except Exception as exc:  # offline: tried again at the next start
        voice_id.log.warning("Couldn't learn Solomon's own voice (%s): %s", name, exc)
        return False


def wav_bytes(
    audio: np.ndarray, sr: int, fmt: str = "WAV", subtype: str | None = None
) -> bytes:
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, audio, sr, format=fmt, subtype=subtype)
    return out.getvalue()


if __name__ == "__main__":  # python -m solomon.solomon_voice out.wav "text" [voice]
    import sys

    a, r = synth(
        sys.argv[2] if len(sys.argv) > 2 else "I am Solomon. How can I help?",
        sys.argv[3] if len(sys.argv) > 3 else None,
    )
    open(sys.argv[1], "wb").write(wav_bytes(a, r))
    print("wrote", sys.argv[1])
