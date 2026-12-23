"""Solomon desktop app: a menu-bar icon that keeps Solomon running in the
background and always listening for "Solomon".

Run:  .venv/bin/python -m solomon.solomon_desktop
(the menu-bar menu can also make it start at login). The LaunchAgent, the HUD
window and the orb's pinning are in solomon_desktop_mac.py.

Privacy by design:
- Microphone audio never leaves this Mac. The wake word (openWakeWord) and
  speech-to-text (faster-whisper) both run locally. Only the sentence you say
  after "Solomon" is sent, as text, to the Solomon server on 127.0.0.1.
- Solomon acts only on speech that begins with its name, every time: a call,
  a video or the room's talk right after a reply is never taken as a follow-up.
- "Private voice" in the tray speaks with the offline system voice (macOS
  `say`), so reply text isn't sent to Microsoft's online neural voice either.
- The mic pauses while the HUD page is listening (no double answers), and
  "Listening" in the tray turns it off completely.
"""

from __future__ import annotations

import collections
import json
import logging
import os
import queue
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import numpy as np

from solomon import echo, palette, voice_id
from solomon.core.paths import get_config_dir

ROOT = Path(__file__).resolve().parents[2]
HOME_DIR = get_config_dir()
KEYS = HOME_DIR / "cloud-keys.env"
SETTINGS = HOME_DIR / "desktop.json"
API = "http://127.0.0.1:8000"  # ensure_services moves it to a free port if another app holds 8000
SR = 16000
CHUNK = 1280  # 80 ms, openWakeWord's frame size

log = logging.getLogger("solomon.desktop")

_DEFAULTS = {
    "listening": True,
    "private_voice": False,
    "mic": "",
    "pause_s": 1.1,
}
_HALLUCINATION = re.compile(
    r"^\W*(thank you|thanks for watching|you|bye|\.+|okay)\W*$", re.I
)
_STOP = re.compile(r"^\W*(stop|wait|enough|quiet|shut up|cancel)\b\W*$", re.I)
# ponytail: speech-to-text spellings of "Solomon"; add more here if it misses you.
_SOLOMON = r"(solomon|solomons|solomon's|salomon|salamon|salaman|soloman|solomun|sol omon|solo man|so lemon|sullomon|shalomon)"
_WAKE_PREFIX = re.compile(r"^\W*(hey|hi|he|okay|ok)?\W*" + _SOLOMON + r"\b\W*", re.I)
# The whole sentence is heard again once the name woke Solomon, and there the
# name itself may come out as other words: "Solomon, go to my Gmail" was written
# "Sell them and go to my Gmail" three times on 2026-12-22, and the brain refused
# to sell anything. Only ever taken off the start, after the name was heard.
_NAME_MISHEARD = re.compile(
    r"^\W*(sell (them|him|it|'?em|a man|among)|solemn|so long|salmon|so let me)\b"
    r"\W*((and|in|on)\b\W*)?",
    re.I,
)
_WAKE_ANY = re.compile(
    r"\b" + _SOLOMON + r"\b", re.I
)  # detection: "Solomon" anywhere in the burst
_STT_HINTS = "Solomon, Gmail, calendar, YouTube, Chrome."
_VIRTUAL = re.compile(
    r"virtual|oculus|vad|stereo mix|sound mapper|hands-free|cable|voicemeeter", re.I
)


# -- settings / environment --------------------------------------------------------


def load_settings() -> dict:
    try:
        return {**_DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        return dict(_DEFAULTS)


def save_settings(s: dict) -> None:
    """Write the app's settings, keeping the voice the HUD chose (solomon_voice owns it)."""
    try:
        on_disk = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        on_disk = {}
    mine = {k: v for k, v in s.items() if k != "voice"}
    keep = {"voice": on_disk["voice"]} if "voice" in on_disk else {}
    SETTINGS.write_text(json.dumps({**mine, **keep}, indent=1), encoding="utf-8")


def _venv_python() -> Path:
    """Solomon's own Python."""
    return ROOT / ".venv" / "bin" / "python"


def load_env() -> None:
    """Solomon's environment (keys stay in memory, never logged)."""
    for k, v in {
        "SOLOMON_NUM_CTX": "8192",
        "UV_NO_SYNC": "1",
    }.items():
        os.environ.setdefault(k, v)
    # Started at login, launchd's PATH has no node for the HUD.
    from solomon import solomon_desktop_mac as desktop_mac

    os.environ["PATH"] = desktop_mac.tool_path(os.environ.get("PATH", ""))
    try:
        for line in KEYS.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ[k.strip()] = v.strip()
    except OSError:
        log.warning("No key file at %s", KEYS)


def _port_open(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), 0.5).close()
        return True
    except OSError:
        return False


_CHILDREN: list[subprocess.Popen] = []


def _is_solomon(port: int) -> bool:
    try:
        return (
            httpx.get(f"http://127.0.0.1:{port}/health", timeout=2).json().get("app")
            == "solomon"
        )
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return False


def _pick_port(first: int, ours, env: str) -> int:
    """`first`, unless another app already holds it: then the next free port. `env` pins it."""
    if os.environ.get(env, "").isdigit():
        return int(os.environ[env])
    for port in range(first, first + 10):
        if not _port_open(port) or ours(port):
            return port
    return first


def _api_port() -> int:
    return _pick_port(8000, _is_solomon, "SOLOMON_API_PORT")


def hud_url() -> str:
    """The HUD, served prebuilt by Solomon's own server (no Node at run time)."""
    return f"{API}/solomon"


def _stt_language() -> str:
    return os.environ.get("SOLOMON_STT_LANGUAGE", "").strip().lower() or "en"


def ensure_services() -> None:
    """Start the Solomon server unless it is already running, and build the HUD it
    serves if the build is missing or older than its sources."""
    global API
    port = _api_port()
    API = f"http://127.0.0.1:{port}"
    if port != 8000:
        log.info("Port 8000 is used by another app; Solomon's server uses %d", port)
    if not _port_open(port):
        log.info("Starting Solomon server")
        services_log = HOME_DIR / "desktop-services.log"
        if services_log.exists() and services_log.stat().st_size > LOG_BYTES:
            services_log.replace(services_log.with_suffix(".log.1"))  # one old one
        services_log.touch(mode=0o600, exist_ok=True)
        services_log.chmod(0o600)
        out = open(services_log, "ab")  # noqa: SIM115 -- lives as long as the child
        _CHILDREN.append(
            subprocess.Popen(
                [str(_venv_python()), "-m", "solomon.cli"]
                + ["serve", "--port", str(port)],
                cwd=ROOT,
                stdout=out,
                stderr=out,
            )
        )
    from solomon import hud_build

    hud_build.ensure_built()  # while the server starts
    for _ in range(360):
        if _port_open(port):
            return
        time.sleep(0.5)
    log.warning("Services did not come up in time")


def _listener_pids(port: int) -> list[int]:
    """Processes listening on ``port``. macOS refuses the system-wide list without root,
    so there each of the user's own processes is asked for its sockets instead."""
    import psutil

    try:
        return [
            c.pid
            for c in psutil.net_connections("tcp")
            if c.laddr and c.laddr.port == port and c.status == "LISTEN" and c.pid
        ]
    except psutil.AccessDenied:
        pids = []
        for proc in psutil.process_iter():
            try:
                if any(
                    c.laddr and c.laddr.port == port and c.status == "LISTEN"
                    for c in proc.net_connections("tcp")
                ):
                    pids.append(proc.pid)
            except psutil.Error:
                pass
        return pids


def stop_server() -> None:
    """Stop Solomon's own server on its port (to load new code), whoever started it."""
    import psutil

    port = int(API.rsplit(":", 1)[1])
    for pid in _listener_pids(port):
        try:
            proc = psutil.Process(pid)
            if "solomon.cli" in " ".join(proc.cmdline()):  # never another app's
                above = [  # the venv launcher above it
                    p for p in proc.parents() if "solomon.cli" in " ".join(p.cmdline())
                ]
                _end([*above, *proc.children(recursive=True), proc])
        except psutil.Error:
            pass


def stop_services() -> None:
    """Stop what this app started, for certain: asked first, and killed after 2 s.
    The server waits for its open connections when asked, and the HUD window holds
    one, so it stayed running after Quit (found left behind three times,
    2026-12-22)."""
    import psutil

    procs: list = []
    for p in _CHILDREN:
        try:
            main = psutil.Process(p.pid)
            procs += [*main.children(recursive=True), main]
        except psutil.Error:
            pass
    _end(procs)


def _end(procs: list) -> None:
    import psutil

    for proc in procs:
        try:
            proc.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=2)
    for proc in alive:
        try:
            proc.kill()
        except psutil.Error:
            pass


def set_autostart(on: bool) -> None:
    from solomon import solomon_desktop_mac as desktop_mac

    desktop_mac.set_autostart(
        on, _venv_python(), ROOT, HOME_DIR / "desktop-launchd.log"
    )


def autostart_on() -> bool:
    from solomon import solomon_desktop_mac as desktop_mac

    return desktop_mac.autostart_on()


# -- presence ------------------------------------------------------------------------------


def report_state(state: str) -> None:
    """Tell the API our voice state, so the Solomon window follows it."""

    def post():
        try:
            httpx.post(f"{API}/v1/solomon/presence", json={"state": state}, timeout=2)
        except Exception:
            pass

    threading.Thread(target=post, daemon=True).start()


def has_speech(audio: np.ndarray) -> bool:
    """Whether a loud moment holds a voice at all (Silero VAD, ~3 ms a burst), so
    room noise never wakes Whisper. A VAD failure counts as speech."""
    try:
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        return bool(
            get_speech_timestamps(audio, VadOptions(min_speech_duration_ms=150))
        )
    except Exception:
        log.warning("VAD failed", exc_info=True)
        return True


OWNER, TOO_SHORT, NOT_OWNER = (
    "the owner",
    "too short to tell who spoke",
    "not the owner",
)


def owner_voice(audio: np.ndarray, strict: bool = False) -> str:
    """Whose voice this is: OWNER, NOT_OWNER, or TOO_SHORT to judge. The server is
    asked: unlike the local voice_id check, it refuses a clip too short to judge
    while an action waits for a yes (#81).
    strict: with a voiceprint, a clip too short to judge isn't taken for the owner's."""
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    if strict and voice_id.active():
        try:
            score = voice_id.score(audio)
        except Exception as exc:  # a broken model must never make Solomon deaf
            log.warning("Voice ID failed: %s", exc)
            score = 1.0
        if score is None:
            return TOO_SHORT
    try:
        r = httpx.post(
            f"{API}/v1/solomon/voice/check",
            params={"rate": SR, "conv": "desktop"},
            content=pcm,
            headers={"Content-Type": "application/octet-stream"},
            timeout=5,
        )
        r.raise_for_status()
        answer = r.json()
        if answer.get("owner") is not False:
            return OWNER
        return TOO_SHORT if answer.get("score") is None else NOT_OWNER
    except Exception as exc:
        log.warning("Voice check failed, checking locally: %s", exc)
        return OWNER if voice_id.is_owner(audio) else NOT_OWNER


def warm_brain() -> None:
    try:
        httpx.post(f"{API}/v1/solomon/warm", json={}, timeout=6)
    except httpx.HTTPError:
        pass  # only a head start: the question opens the connection itself


def louder_room(noise: float, audio: np.ndarray) -> float:
    """The quiet level after a loud stretch with no voice in it (a fan came on, a
    window opened): moved toward that loudness, so it stops setting off the
    wake check. Capped, so one slammed door doesn't deafen Solomon."""
    level = float(np.sqrt(np.mean((audio * 32768.0) ** 2)))
    return noise * 0.8 + min(level, 2000.0) * 0.2


# -- voice out ------------------------------------------------------------------------

# PortAudio is reset after a mic error; playback must not run while that happens.
AUDIO_LOCK = threading.Lock()


# Solomon's voice reaches the mic for a moment after it stops (the room's echo).
ECHO_TAIL_S = 0.8
_EMAIL = re.compile(r"<?[\w.+-]+@[\w-]+(\.[\w-]+)+>?")
_LONG_NUMBER = re.compile(r"\+?\d[\d\s().-]{5,}\d")


def speakable(text: str) -> str:
    """What may be read aloud: an address or a phone or card number from a page or
    an email never is (the room hears it, and so does Solomon's own mic)."""
    text = _EMAIL.sub("that address", text)
    return _LONG_NUMBER.sub(
        lambda m: m[0] if len(re.sub(r"\D", "", m[0])) < 7 else "that number", text
    )


# How long the offline voice stands in after the online one failed.
ONLINE_RETRY_S = 60
# One conversation: what was said is sent along until this long after its last
# turn (the server's SESSION_S, for what was done), the newest HISTORY_KEPT lines.
SESSION_S = 1800
HISTORY_KEPT = 16
OUT_BUFFER_S = 0.1  # sound held ready in the output stream
OUT_LEAD_S = 0.05  # silence into a stream just opened
OUT_IDLE_S = 8.0  # the stream stays open this long after the last sentence


def offline_voice() -> str:
    """The Mac voice that speaks offline: SOLOMON_SAY_VOICE, else the best English
    one installed (a Premium or Enhanced voice from System Settings > Accessibility
    > Spoken Content sounds far better than the built-in one), else Samantha."""
    named = os.environ.get("SOLOMON_SAY_VOICE", "").strip()
    return named or _best_say_voice()


_SAY_LINE = re.compile(r"^(.+?)\s+(en[_-]\w+)\s+#")


def _best_say_voice() -> str:
    if "voice" not in _SAY_CACHE:
        try:
            listed = subprocess.run(
                ["say", "-v", "?"], capture_output=True, text=True, timeout=5
            ).stdout
        except (OSError, subprocess.SubprocessError):
            listed = ""
        names = [m[1].strip() for m in map(_SAY_LINE.match, listed.splitlines()) if m]
        _SAY_CACHE["voice"] = next(
            (n for grade in ("(Premium)", "(Enhanced)") for n in names if grade in n),
            "Samantha",
        )
    return _SAY_CACHE["voice"]


_SAY_CACHE: dict[str, str] = {}


class Mouth:
    """Speaks sentences in order on its own thread; stop() cuts it off at once."""

    def __init__(self, settings: dict):
        self.s = settings
        self.q: queue.Queue[tuple[int, str]] = queue.Queue()
        # Sentences are synthesized one ahead of playback, so there's no gap between them.
        self.ready: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.gen = 0
        self.busy = False
        self.last_spoke = 0.0
        self.said: collections.deque = collections.deque(maxlen=8)  # (time, sentence)
        self.upcoming: list[tuple[int, str]] = []  # (gen, sentence) not yet played
        self._say: subprocess.Popen | None = None  # macOS `say`, while it speaks
        self._out = None  # the output stream, open while sentences follow each other
        self._online_after = 0.0  # the online voice failed: offline until this time
        from solomon import solomon_voice

        solomon_voice.warm()  # so the first reply isn't held up by the imports
        threading.Thread(target=self._synth, daemon=True, name="solomon-voice").start()
        threading.Thread(target=self._loop, daemon=True, name="solomon-mouth").start()

    def say(self, text: str) -> None:
        text = speakable(text)
        if re.search(r"[a-z0-9]", text, re.I):
            self.upcoming.append((self.gen, text))
            self.q.put((self.gen, text))

    def stop(self) -> None:
        self.gen += 1  # the player fades out within one 40 ms block
        self.upcoming.clear()
        if self._say is not None and self._say.poll() is None:
            self._say.terminate()

    def recent(self) -> list[str]:
        """What Solomon said in the last 20 s, is saying now, and is about to say:
        whatever the mic may hear of its own voice."""
        now = time.time()
        return [t for at, t in self.said if now - at < 20] + [
            t for g, t in list(self.upcoming) if g == self.gen
        ]

    def echo(self, heard: str) -> bool:
        """True when the mic mostly caught Solomon's own words (the desktop mic has no echo cancelling)."""
        return echo.is_echo(heard, self.recent())

    @property
    def echoing(self) -> bool:
        """Speaking, or just stopped: its own voice may still be reaching the mic."""
        return self.speaking or time.time() - self.last_spoke < ECHO_TAIL_S

    @property
    def speaking(self) -> bool:
        return self.busy or not self.q.empty() or not self.ready.empty()

    def _edge(self, text: str) -> tuple[np.ndarray, int]:
        from solomon import solomon_voice

        return solomon_voice.synth(text)  # the voice chosen in the HUD

    def _play(self, audio: np.ndarray, sr: int, gen: int) -> None:
        """Into one output stream that stays open while sentences follow each other,
        so there is no gap or pop between them; cut off with a 10 ms fade.

        Against crackle: the sound is brought to the speakers' own rate here, in
        one piece; the stream holds OUT_BUFFER_S of sound, so a busy moment (the
        speech models, the page being read) does not empty it; and a stream just
        opened is given a moment of silence first, while the speakers wake."""
        import sounddevice as sd

        from solomon import solomon_voice

        rate = int(sd.query_devices(kind="output")["default_samplerate"])
        audio, sr = solomon_voice.to_rate(audio, sr, rate)
        if self._out is None or self._out.samplerate != sr:
            self._close()
            self._out = sd.OutputStream(
                samplerate=sr, channels=1, dtype="float32", latency=OUT_BUFFER_S
            )
            self._out.start()
            self._out.write(np.zeros(int(sr * OUT_LEAD_S), np.float32))
        block, dropped = sr // 25, 0
        for i in range(0, len(audio), block):
            if gen != self.gen:
                tail = audio[i : i + sr // 100]
                self._out.write(tail * np.linspace(1, 0, len(tail), dtype=np.float32))
                break
            dropped += bool(self._out.write(audio[i : i + block]))
        if dropped:  # heard as a crackle: logged, so it can be traced to a moment
            log.warning(
                "The voice dropped out %d times in %.1f s of sound",
                dropped,
                len(audio) / sr,
            )

    def _close(self) -> None:
        if self._out is not None:
            try:
                self._out.stop()  # plays out what is buffered
                self._out.close()
            except Exception:
                log.warning("Closing the voice stream failed", exc_info=True)
            self._out = None

    def _local(self, text: str, gen: int) -> None:
        """The offline voice: macOS's `say`."""
        voice = offline_voice()
        self._say = subprocess.Popen(["say", "-v", voice, "--", text])  # no shell
        while gen == self.gen and self._say.poll() is None:
            time.sleep(0.1)
        if self._say.poll() is None:
            self._say.terminate()

    def _synth(self) -> None:
        while True:
            gen, text = self.q.get()
            if gen != self.gen:
                continue
            audio = None
            # After a failure the offline voice speaks for a while: no silence
            # before every sentence, and one voice through a whole answer.
            if not self.s["private_voice"] and time.time() >= self._online_after:
                try:
                    audio = self._edge(text)
                except Exception as exc:
                    self._online_after = time.time() + ONLINE_RETRY_S
                    log.warning(
                        "Online voice failed (%s); the offline voice speaks for %d s",
                        type(exc).__name__,
                        ONLINE_RETRY_S,
                    )
            self.ready.put((gen, text, audio))

    def _loop(self) -> None:
        while True:
            try:  # whatever goes wrong with one sentence, the next is still spoken
                self._speak_next()
            except Exception:
                log.warning("Speaking failed", exc_info=True)
                self._out = None  # a dead stream (device change): open a new one next
                self.busy = False

    def _speak_next(self) -> None:
        try:
            # Kept open between an answer's parts and for a follow-up: every
            # opening wakes the speakers again.
            gen, text, audio = self.ready.get(timeout=OUT_IDLE_S)
        except queue.Empty:  # nothing more to say: let the sound device sleep
            with AUDIO_LOCK:
                self._close()
            gen, text, audio = self.ready.get()
        try:
            self.upcoming.remove((gen, text))
        except ValueError:  # stop() cleared the list meanwhile
            pass
        if gen != self.gen:
            return
        self.busy = True
        self.said.append((time.time(), text))
        try:
            if audio is not None:
                with AUDIO_LOCK:
                    self._play(*audio, gen)
            else:
                self._local(text, gen)
        finally:
            self.busy = False
            self.last_spoke = time.time()


# -- brain --------------------------------------------------------------------------------


class Brain:
    SYSTEM = (
        "You are Solomon, the user's personal AI assistant. Address the user as 'sir'. "
        "Your manner is calm, confident and precise. You are an AI: if asked what you are or "
        "which model answers, say so honestly. "
        "You are speaking out loud: answer in one to three short sentences, no lists or markdown."
    )

    def __init__(self, mouth: Mouth):
        self.mouth = mouth
        self.history: list[dict] = []
        self.last_turn = 0.0  # when the conversation last moved
        self.thinking = (
            False  # asked, and not a word of the answer yet: the orb shows it
        )
        self._one = threading.Lock()  # a follow-up waits for the answer before it

    @classmethod
    def system_prompt(cls) -> str:
        reply_language = os.environ.get("SOLOMON_REPLY_LANGUAGE", "").strip()
        if not reply_language:
            return cls.SYSTEM
        return f"{cls.SYSTEM} Always reply in {reply_language}, whatever language the request is in."

    @property
    def busy(self) -> bool:
        """A request is being worked on or answered."""
        return self._one.locked()

    def ask(self, text: str, on_text=None) -> str:
        with self._one:
            self.thinking = True
            try:
                return self._ask(text)
            finally:
                self.thinking = False

    def recall(self) -> None:
        """Take up the conversation where it was before a restart: what was said in
        the last SESSION_S, from the transcript the server keeps."""
        try:
            entries = httpx.get(
                f"{API}/v1/solomon/history", params={"limit": HISTORY_KEPT}, timeout=5
            ).json()["entries"]
        except Exception as exc:  # no memory of it is not a reason not to start
            log.warning("Couldn't recall the conversation: %s", exc)
            return
        recent = [e for e in entries if time.time() - e.get("ts", 0) < SESSION_S]
        self.history = [
            {
                "role": "user" if e.get("role") == "user" else "assistant",
                "content": str(e.get("text", "")),
            }
            for e in recent
        ]
        self.last_turn = max((e.get("ts", 0) for e in recent), default=0.0)

    def _ask(self, text: str) -> str:
        if time.time() - self.last_turn > SESSION_S:
            self.history.clear()  # a long silence: a new conversation
        self.last_turn = time.time()
        self.history.append({"role": "user", "content": text})
        messages = [
            {"role": "system", "content": self.system_prompt()},
            *self.history[-HISTORY_KEPT:],
        ]
        gen = self.mouth.gen
        full = pending = ""
        try:
            with httpx.stream(
                "POST",
                f"{API}/v1/solomon/reply/stream",
                timeout=180,
                json={
                    "conversation_id": "desktop",
                    "messages": messages,
                    "spoken": True,
                },
            ) as r:
                r.raise_for_status()
                for delta in r.iter_text():
                    if gen != self.mouth.gen:  # interrupted
                        break
                    full += delta
                    pending += delta
                    while m := re.match(r"^([\s\S]*?[.!?…])(\s+)", pending):
                        self.thinking = False
                        self.mouth.say(m.group(1))
                        pending = pending[m.end() :]
        except Exception as exc:
            log.warning("Brain request failed: %s", exc)
            full = full or "Sorry sir, I can't reach my brain right now."
            pending = pending or full
        if gen == self.mouth.gen:
            self.mouth.say(pending)
        self.history.append({"role": "assistant", "content": full.strip()})
        self.last_turn = time.time()
        return full


# -- ears ------------------------------------------------------------------------------------


def _mic_api(sd) -> int:  # noqa: ANN001
    """The sound system whose mics are listed: Core Audio, the default."""
    return sd.default.hostapi


def pick_mic(wanted: str) -> int | None:
    import sounddevice as sd

    api = _mic_api(sd)
    mics = [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0 and d["hostapi"] == api
    ]
    if wanted:
        hit = next((i for i, n in mics if wanted.lower() in n.lower()), None)
        if hit is not None:
            return hit
    default = sd.default.device[0]
    if (
        default is not None
        and default >= 0
        and not _VIRTUAL.search(sd.query_devices(default)["name"])
    ):
        return default
    return next((i for i, n in mics if not _VIRTUAL.search(n)), None)


def list_mics() -> list[str]:
    import sounddevice as sd

    api = _mic_api(sd)
    return [
        d["name"]
        for d in sd.query_devices()
        if d["max_input_channels"] > 0
        and d["hostapi"] == api
        and not _VIRTUAL.search(d["name"])
    ]


class MicLost(RuntimeError):
    """The microphone stopped handing over sound (unplugged, asleep, taken away)."""


class Mic:
    """The microphone, read without losing sound. PortAudio hands every 80 ms to a
    queue on its own thread, so what is said while Whisper checks for the wake word
    (about a third of a second on this thread) is still there to hear afterwards.
    Open only while Solomon listens: closed, macOS's orange dot goes out."""

    KEEP_S = 30  # the most sound kept waiting; older than that is dropped
    SILENT_S = 2.0  # no sound at all for this long: the microphone is gone

    def __init__(self, sd, device) -> None:  # noqa: ANN001
        self.q: queue.Queue[np.ndarray] = queue.Queue(self.KEEP_S * SR // CHUNK)
        self.dropped = 0
        self.stream = sd.InputStream(
            samplerate=SR,
            channels=1,
            dtype="int16",
            blocksize=CHUNK,
            device=device,
            callback=self._on_sound,
        )

    def _on_sound(self, data, _frames, _when, status) -> None:  # noqa: ANN001
        if status:  # PortAudio itself ran over
            self.dropped += 1
        try:
            self.q.put_nowait(data[:, 0].copy())
        except queue.Full:
            self.dropped += 1

    def __enter__(self) -> Mic:
        self.stream.start()
        return self

    def __exit__(self, *_exc) -> None:  # noqa: ANN002
        self.stream.stop()
        self.stream.close()

    def read(self) -> np.ndarray:
        """The next 80 ms, waiting for it if none is ready."""
        try:
            return self.q.get(timeout=self.SILENT_S)
        except queue.Empty:
            raise MicLost("the microphone sent no sound") from None

    def flush(self) -> None:
        """Forget what came in while Solomon was busy with something long: it is
        not a follow-up to a question not yet asked."""
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                return


# "Learn my voice" opens the voice setup in the window (recording there, never by ear:
# by ear it learned Solomon's own prompts). The server answers it and "forget my voice".
_LEARN = re.compile(r"\b(learn|train on|record|set up|remember) my voice\b", re.I)


class Ears:
    def __init__(self, app: SolomonApp):
        self.app = app
        self.restart = threading.Event()
        self.ready = threading.Event()  # the speech models are loaded

    def _models(self):
        from faster_whisper import WhisperModel

        # No ready-made offline "Solomon" detector exists, so a tiny Whisper model checks the
        # first moment of every burst of speech (~0.3 s on an idle CPU), then base.en hears the rest.
        wake = WhisperModel("tiny.en", device="cpu", compute_type="int8", cpu_threads=2)
        stt = WhisperModel(
            os.environ.get("SOLOMON_DESKTOP_STT", "base.en"),
            device="cpu",
            compute_type="int8",
        )
        return wake, stt

    @staticmethod
    def burst_text(wake, audio: np.ndarray) -> str:
        segs, _ = wake.transcribe(
            audio,
            language="en",
            beam_size=1,
            hotwords="Solomon",
            without_timestamps=True,
        )
        # Never logged: this is whatever was said in the room, to anyone.
        return " ".join(seg.text for seg in segs)

    def _load(self):  # noqa: ANN202
        """The speech models, tried again until they load: a failed download or a
        full disk must show as a problem, never as a Solomon that looks ready and
        hears nothing."""
        while True:
            try:
                return self._models()
            except Exception:
                log.warning(
                    "Speech models didn't load; retrying in 10 s", exc_info=True
                )
                self.app.set_state("error")
                time.sleep(10)

    def _off(self) -> bool:
        """Not listening: "Listening" is off in the menu, or the HUD's voice setup
        is recording the owner's lines."""
        return not self.app.s["listening"] or self.app.voice_setup_open

    def run(self) -> None:
        import sounddevice as sd

        wake, stt = self._load()
        log.info("Ears ready")
        self.ready.set()
        voice_id.ensure_model()  # first start: fetch it now, for the voice setup
        from solomon import solomon_voice

        threading.Thread(target=solomon_voice.teach_voice_id, daemon=True).start()
        while True:
            self.restart.clear()
            if self._off():  # the microphone stays closed, not just unheard
                self.app.set_state("paused")
                time.sleep(0.3)
                continue
            dev = pick_mic(self.app.s["mic"])
            try:
                with Mic(sd, dev) as mic:
                    log.info(
                        "Listening on %s",
                        sd.query_devices(dev)["name"]
                        if dev is not None
                        else "default mic",
                    )
                    self._loop(mic, wake, stt)
                    if mic.dropped:
                        log.warning("The microphone lost %d blocks", mic.dropped)
            except (sd.PortAudioError, MicLost):
                log.warning("Microphone error; retrying in 5 s", exc_info=True)
                self.app.set_state("error")
                time.sleep(5)
                # A dead stream (device reset, sleep, a mic unplugged) leaves PortAudio in a bad
                # state; reopening on top of it can corrupt memory and kill the app. Start it fresh.
                try:
                    with AUDIO_LOCK:
                        sd._terminate()
                        sd._initialize()
                except Exception:
                    log.warning("Audio reset failed", exc_info=True)
            except Exception:  # hearing went wrong, not the microphone: no reset
                log.warning("Listening failed; starting again", exc_info=True)
                time.sleep(1)

    def _loop(self, stream, wake, stt) -> None:
        mouth = self.app.mouth
        noise = 300.0
        # The 0.4 s before the trigger: the soft start of "Ul-tron" is under the
        # loudness bar, and Whisper hears nothing without it.
        pre: collections.deque = collections.deque(maxlen=5)
        while not self.restart.is_set():
            if self._off():
                return  # run() closes the microphone until listening is back on
            chunk = stream.read()
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            # While Solomon talks (and for the room's echo just after) its own voice
            # reaches the mic: then only a much louder voice counts, and it must be a
            # real interruption, not Solomon's words coming back.
            echoing = mouth.echoing
            loud = level > max(noise * (6 if echoing else 3), 500)
            if loud:
                frames, quiet, peak = [chunk], 0, level
                # Up to 1.6 s, or until 0.48 s of silence. Staying in needs a lower bar than
                # getting in: a quiet laptop mic dips below the trigger level mid-word.
                while len(frames) < 20 and quiet < 6:
                    c = stream.read()
                    frames.append(c)
                    lv = float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))
                    peak = max(peak, lv)
                    quiet = quiet + 1 if lv < max(noise * 1.8, 250) else 0
                frames = [*pre, *frames]
                pre.clear()
                audio = np.concatenate(frames).astype(np.float32) / 32768.0
                if not has_speech(audio):  # a door, typing, a fan: no Whisper for it
                    if not echoing:  # a room that got louder becomes the new quiet
                        noise = louder_room(noise, audio)
                    continue
                audio = np.concatenate(
                    [audio, np.zeros(SR // 4, np.float32)]
                )  # Whisper mishears clipped endings
                log.info(
                    "Wake burst %.2fs, peak %.0f, noise %.0f",
                    len(audio) / SR,
                    peak,
                    noise,
                )
                heard = self.burst_text(wake, audio)
                self._burst(stream, stt, frames, noise, heard, audio, echoing)
            else:
                pre.append(chunk)
                noise = noise * 0.98 + level * 0.02 if not echoing else noise
                self.app.set_state(
                    "speaking"
                    if mouth.speaking
                    else "thinking"
                    if self.app.brain.thinking
                    else "idle"
                )

    def _burst(self, stream, stt, frames, noise, heard, audio, echoing) -> None:  # noqa: ANN001
        """What a burst of speech starts: listening after the wake word, or, while
        Solomon talks, stopping at a stop word. Nothing else is listened to."""
        mouth = self.app.mouth
        said = mouth.recent()
        if echoing and mouth.echo(heard):
            log.info("Ignored: Solomon's own voice")
            return
        own_name = any(_WAKE_ANY.search(t) for t in said) if echoing else False
        if _WAKE_ANY.search(heard) and not own_name and voice_id.is_owner(audio):
            mouth.stop()
            self.app.set_state("hearing")
            self._hear(stream, stt, frames, noise)
        elif echoing and _STOP.match(heard):
            log.info("Stopped by voice")
            mouth.stop()

    def _hear(self, stream, stt, frames, noise) -> None:  # noqa: ANN001
        s = self.app.s
        start = last_voice = time.time()
        voiced = bool(frames)
        # While the user speaks: have the connection to the AI provider open.
        threading.Thread(target=warm_brain, daemon=True).start()
        # Solomon's own voice can only be in this if it spoke while this was heard.
        own_voice = self.app.mouth.echoing
        while time.time() - start < 20:
            chunk = stream.read()
            frames.append(chunk)
            own_voice = own_voice or self.app.mouth.echoing
            if float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) > max(
                noise * 2.5, 400
            ):
                last_voice, voiced = time.time(), True
            if voiced and time.time() - last_voice > s["pause_s"]:
                break
            if not voiced and time.time() - start > 5:
                self.app.set_state("idle")
                self.app.mouth.say("Yes, sir?")
                return
        audio = np.concatenate(frames).astype(np.float32) / 32768.0
        self.app.set_state("thinking")
        # beam 5 + the words Solomon hears most: as fast as greedy here, fewer mishearings
        # ("bug boundary"). For more accuracy set SOLOMON_DESKTOP_STT=small (about 4x slower on CPU).
        segs, _ = stt.transcribe(
            audio,
            language=_stt_language(),
            beam_size=5,
            vad_filter=True,
            initial_prompt=_STT_HINTS,
            hotwords=os.environ.get("SOLOMON_STT_HOTWORDS", "").strip() or None,
        )
        text = " ".join(seg.text for seg in segs).strip()
        text = _WAKE_PREFIX.sub("", text).strip()
        text = _NAME_MISHEARD.sub("", text).strip()
        stream.flush()  # what came in while transcribing was not said to Solomon
        if not text or _HALLUCINATION.match(text):
            self.app.mouth.say("Yes, sir?")
            return
        # "Open Safari" after "Chrome or Safari?" repeats Solomon's word, but is the
        # answer: it is only an echo if Solomon was speaking while it was heard.
        if own_voice and self.app.mouth.echo(text):
            log.info("Ignored: Solomon's own voice")
            return
        # With a voiceprint, a command needs a match; only "stop" may be too short to judge.
        whose = owner_voice(audio, strict=not _STOP.match(text))
        if whose != OWNER:
            log.info("Ignored: %s", whose)
            if whose == TOO_SHORT:  # said to Solomon, so it says why nothing happens
                self.app.mouth.say("I couldn't tell that was you. Say a little more.")
            self.app.set_state("idle")
            return
        log.info("Heard: %s", text[:200])  # only what was said to Solomon, by its owner
        self.app.received()
        if _LEARN.search(text):
            open_hud()
        if _STOP.match(text):
            self.app.mouth.stop()
            threading.Thread(target=self._cancel_pending, daemon=True).start()
            return
        if self.app.brain.busy:
            # Said in the middle of a task: the task stops and this is answered,
            # with what was asked before and the steps taken so far still known
            # ("what are you doing?", "no, the other label").
            self.app.mouth.stop()
            self._cancel_pending(quiet=True)
        threading.Thread(target=self.app.brain.ask, args=(text,), daemon=True).start()

    def _cancel_pending(self, quiet: bool = False) -> None:
        """A spoken "cancel" or "stop" also drops the action the server holds for a
        yes and ends the task it is working on, between two steps. *quiet*: a new
        request is taking its place, so nothing is said."""
        try:
            r = httpx.post(
                f"{API}/v1/solomon/cancel",
                json={"conversation_id": "desktop"},
                timeout=3,
            )
            did = r.json()
            if not quiet and (did.get("cancelled") or did.get("stopped")):
                self.app.mouth.say("Stopped." if did.get("stopped") else "Cancelled.")
        except Exception as exc:
            log.warning("Couldn't cancel on the server: %s", exc)


# -- HUD window + floating widget ------------------------------------------------------------------


def _hud_window():  # noqa: ANN201 -- (pid, AX window)
    """The open HUD app window (a browser window titled just "Solomon"), or 0."""
    from solomon import solomon_desktop_mac as desktop_mac

    return desktop_mac.hud_window() or 0


_HUD_LAUNCH_LOCK = threading.Lock()


def _focus_hud() -> bool:
    """Bring an existing HUD window to the front, returning True if one was found."""
    from solomon import solomon_desktop_mac as desktop_mac

    hwnd = _hud_window()
    if hwnd:
        desktop_mac.raise_window(hwnd)
        return True
    # This process is sometimes refused the look at other apps' windows that the
    # server is allowed (logged at nine starts on 2026-12-22): a minimised HUD
    # never came back, and each "Open" made another window. The server looks too.
    try:
        r = httpx.post(f"{API}/v1/solomon/hud/raise", json={}, timeout=3)
        return bool(r.json().get("raised"))
    except Exception:  # no server yet: there is no HUD either
        return False


def close_hud() -> None:
    """Quitting takes Solomon's window along: closed here, or by the server when
    this process is refused the look at other apps' windows."""
    from solomon import solomon_desktop_mac as desktop_mac

    try:
        if not desktop_mac.close_hud_windows():
            httpx.post(f"{API}/v1/solomon/hud/close", json={}, timeout=3)
    except Exception:  # the server is already gone: nothing more to do here
        log.warning("Couldn't close the HUD window", exc_info=True)


def _hud_command(url: str) -> list[str] | None:
    """How to open the HUD as an app window (no tabs, no address bar), or None to use
    the default browser: Chrome, Edge or Brave."""
    from solomon import solomon_desktop_mac as desktop_mac

    return desktop_mac.hud_command(url)


def open_hud() -> None:
    """Open the HUD in its own app window (no tabs, no address bar) once the web server
    is up, or bring the one already open to the front."""
    if _focus_hud():
        return
    if not _HUD_LAUNCH_LOCK.acquire(blocking=False):  # one launch at a time
        return

    def go():
        try:
            # Wait for Solomon's own server (ensure_services may move it off 8000)
            # and the HUD build it serves.
            from solomon import hud_build

            for _ in range(240):
                port = int(API.rsplit(":", 1)[1])
                if hud_build.ready.is_set() and _is_solomon(port):
                    break
                time.sleep(0.5)
            url = f"{hud_url()}?app=1"  # app=1: the page can float
            if _focus_hud():
                return
            cmd = _hud_command(url)
            if cmd:  # fixed exe paths, arg lists, no shell (semgrep false positive)
                subprocess.Popen(cmd)  # nosemgrep
            else:
                webbrowser.open(url)
            # Keep the guard briefly until the browser creates its window so rapid clicks don't duplicate it.
            for _ in range(20):
                if _hud_window():
                    break
                time.sleep(0.25)
        finally:
            _HUD_LAUNCH_LOCK.release()

    try:
        threading.Thread(target=go, daemon=True, name="solomon-open-hud").start()
    except BaseException:
        _HUD_LAUNCH_LOCK.release()
        raise


def float_hud(on: bool) -> None:
    """Vision mode while Solomon works on the Mac: shrink the HUD window to a small camera
    that stays on top of every app (drag it by its title bar), then put it back."""
    from solomon import solomon_desktop_mac as desktop_mac

    desktop_mac.float_hud(on)


def orb_frames(state: str, size: int):
    """The floating orb: loops rendered from the HUD's v3 neural orb (scripts/make_widget_orb.py)."""
    from PIL import Image, ImageOps, ImageSequence

    look = {"starting": "idle", "paused": "idle"}.get(state, state)
    frames = []
    with Image.open(Path(__file__).with_name("widget_orb") / f"{look}.webp") as im:
        for f in ImageSequence.Iterator(im):
            f = f.convert("RGBA").resize((size, size), Image.LANCZOS)
            if state in (
                "starting",
                "paused",
            ):  # grey while starting up or with the mic off
                f = Image.merge(
                    "RGBA",
                    (*ImageOps.grayscale(f).convert("RGB").split(), f.getchannel("A")),
                )
            frames.append(f)
    return frames


def display_scale() -> float:
    """Real pixels per Tk unit: 1, because Tk measures in points on macOS and the
    system draws them at the screen's density."""
    return 1.0


def _desktop_bounds() -> tuple[int, int, int, int]:
    """Every monitor together (the virtual desktop) as x, y, w, h."""
    from solomon import solomon_desktop_mac as desktop_mac

    return desktop_mac.desktop_bounds()


class Widget:
    """Small always-on-top orb, just the ball: dim when idle, bright while you talk
    to Solomon. Click = open Solomon, drag = move, right-click = menu."""

    ALPHA = {
        "idle": 0.9,
        "hearing": 1.0,
        "thinking": 1.0,
        "speaking": 1.0,
        "paused": 0.55,
        "error": 0.9,
        "starting": 0.6,
    }
    ACTIVE = ("hearing", "thinking", "speaking")
    SIZE = 96

    def __init__(self, app: SolomonApp):
        import tkinter as tk

        self.app = app
        self.SIZE = round(96 * display_scale())  # same look at any display scale
        self.root = tk.Tk()
        self.root.withdraw()
        # A menu-bar app: no Dock icon (Tk has made NSApp by now).
        from solomon import solomon_desktop_mac as desktop_mac

        desktop_mac.accessory_app()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = app.s.get("widget_pos") or (sw - self.SIZE - 24, sh - self.SIZE - 90)
        # keep it on screen, counting every monitor (the virtual desktop)
        vx, vy, vw, vh = _desktop_bounds()
        x, y = (
            min(max(vx, x), vx + vw - self.SIZE),
            min(max(vy, y), vy + vh - self.SIZE),
        )
        from solomon import overlay_window_mac

        # Just the ball: no name under it and nothing behind it.
        self.orb = overlay_window_mac.OverlayWindow(
            self.SIZE,
            self.SIZE,
            x,
            y,
            {
                "down": self._down,
                "drag": self._drag,
                "up": self._up,
                "menu": self._menu,
            },
        )
        self.frames: dict[str, list] = {}
        self.tick, self.press, self.shown, self.alpha = 0, None, None, -1.0
        # Rendering all looks takes a few seconds, so do it off the UI thread.
        self.pil: dict[str, list] = {}

        def render():
            try:
                for st in (
                    "idle",
                    "starting",
                    "paused",
                    "hearing",
                    "speaking",
                    "thinking",
                    "error",
                ):
                    # twice the pixels: sharp on a Retina screen
                    self.pil[st] = orb_frames(st, self.SIZE * 2)
            except Exception:
                log.exception("Orb rendering failed")

        threading.Thread(target=render, daemon=True, name="solomon-orb").start()
        self._pill_init(sw)
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="Solomon", command=open_hud)
        self.menu.add_command(label="Hide this widget", command=app.toggle_widget)
        self._frame()

    def _pill_init(self, sw: int) -> None:
        """Pilot mode's pill (drawn by pilot_pill): top center, see-through to clicks."""
        from solomon import overlay_window_mac, pilot_pill

        self.pill_k = self.SIZE / 96
        self.pill_size = (
            round(pilot_pill.W * self.pill_k),
            round(pilot_pill.H * self.pill_k),
        )
        w, h = self.pill_size
        top = round(34 * self.pill_k)  # below the menu bar
        self.pill = overlay_window_mac.OverlayWindow(w, h, (sw - w) // 2, top)
        self.pill_shown = False
        self.pill_last: tuple = ()

    def _pill_frame(self) -> None:
        from solomon import overlay_window_mac, pilot_pill

        status, info = self.app.pilot, self.app.pilot_info
        if bool(status) != self.pill_shown:
            self.pill.show(bool(status))
            self.pill_shown = bool(status)
        if not status:
            return
        working = pilot_pill.mood(status) == "busy" and status != "ready"
        secs = (
            time.time() - info["since"] if working and info["since"] else info["took"]
        )
        frame = (status, info["step"], round(secs, 1), self.tick if working else 0)
        if frame == self.pill_last:  # idle: nothing moves, nothing to draw
            return
        self.pill_last = frame
        # twice the pixels: sharp on a Retina screen
        img = pilot_pill.render(status, info["step"], secs, self.tick, self.pill_k * 2)
        self.pill.set_image(overlay_window_mac.ns_image(img, *self.pill_size))

    def _down(self, x: float, y: float) -> None:
        self.press = [x, y, *self.orb.position(), False]

    def _drag(self, x: float, y: float) -> None:
        if not self.press:
            return
        x0, y0, wx, wy, moved = self.press
        dx, dy = x - x0, y - y0
        if moved or abs(dx) + abs(dy) > 4:
            self.press[4] = True
            self.orb.move(wx + dx, wy + dy)

    def _up(self, _x: float, _y: float) -> None:
        if self.press and self.press[4]:
            self.app.s["widget_pos"] = [round(v) for v in self.orb.position()]
            save_settings(self.app.s)
        elif self.press:
            open_hud()
        self.press = None

    def _menu(self, x: float, y: float) -> None:
        self.menu.tk_popup(round(x), round(y))

    def _frame(self):
        if self.app.done:
            self.orb.close()
            self.pill.close()
            self.root.destroy()
            return
        self._pill_frame()
        state = self.app.state or "starting"
        visible = self.app.s.get("widget", True)
        if visible != self.shown:
            self.orb.show(visible)
            self.shown = visible
        # The menu-bar icon may only be touched from this (the main) thread.
        self.app.sync_icon()
        active = state in self.ACTIVE
        if visible:
            alpha = self.ALPHA[state]
            if alpha != self.alpha:
                self.orb.set_alpha(alpha)
                self.alpha = alpha
            from solomon import overlay_window_mac

            for st in (
                state,
                "idle",
            ):  # the idle look stands in until this state's frames are drawn
                if st not in self.frames and st in self.pil:
                    # The drawn frames are dropped once AppKit holds them.
                    self.frames[st] = [
                        overlay_window_mac.ns_image(f, self.SIZE, self.SIZE)
                        for f in self.pil.pop(st)
                    ]
            frames = self.frames.get(state) or self.frames.get("idle")
            if frames:
                self.tick += 1
                self.orb.set_image(frames[self.tick % len(frames)])
        # Calm states turn at half speed: half the wake-ups too, not a skipped frame.
        busy = active or self.pill_shown
        self.root.after(70 if busy else 140, self._frame)

    def run(self):
        self.root.mainloop()


# -- tray app -----------------------------------------------------------------------------------


class SolomonApp:
    COLORS = {
        "idle": palette.VIOLET,
        "hearing": palette.VIOLET_LIGHT,
        "thinking": palette.LAVENDER,
        "speaking": palette.VIOLET_DEEP,
        "paused": palette.GREY,
        "error": palette.AMBER,
        "starting": palette.GREY,
        "received": palette.GREEN,
    }
    # What the menu-bar icon says at a glance. Its dot breathes while the name
    # will be heard (also in the middle of a task); a ring with no dot is not
    # listening; a full disc is taking your words, and turns green for a moment
    # once they are received.
    LISTENING = {"idle", "thinking", "speaking"}
    FULL = {"hearing", "received"}
    RECEIVED_S = 1.2
    BREATH = (6, 8, 10, 12, 10, 8)  # the dot's radius, one step each 0.3 s
    TIPS = {
        "idle": 'Solomon: listening, say "Solomon"',
        "hearing": "Solomon: hearing you",
        "received": "Solomon: got it",
        "thinking": 'Solomon: working, and listening: say "Solomon, stop" or anything else',
        "speaking": 'Solomon: speaking, and listening for "Solomon"',
        "paused": "Solomon: microphone off",
        "error": "Solomon: can't listen right now (see desktop.log)",
        "starting": "Solomon: starting up",
    }

    def __init__(self):
        self.started = time.time()
        self.s = load_settings()
        self.mouth = Mouth(self.s)
        self.brain = Brain(self.mouth)
        self.ears = Ears(self)
        self.pilot = ""  # Pilot mode's status while it is on ("" = off)
        self.pilot_info = {"step": 0, "since": 0.0, "took": 0.0}
        self.voice_setup_open = False
        self.state = ""
        self.icon = None
        self.painted: tuple[str, int] = ("", 0)  # the look the tray icon shows
        self.received_at = 0.0  # when the owner's words were last taken
        self._images: dict = {}
        self.done = False

    def _image(self, look: str, dot: int):
        """The icon for a look: a ring, with a dot of radius *dot* (0: none), or a
        full disc. Drawn once each."""
        from PIL import Image, ImageDraw

        if (look, dot) not in self._images:
            rgb = self.COLORS[look] + (255,)
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            if look in self.FULL:
                d.ellipse((4, 4, 60, 60), fill=rgb)
            else:
                d.ellipse((4, 4, 60, 60), outline=rgb, width=6)
                if dot:
                    d.ellipse((32 - dot, 32 - dot, 32 + dot, 32 + dot), fill=rgb)
            self._images[look, dot] = img
        return self._images[look, dot]

    def received(self) -> None:
        """The owner's words were taken: the icon shows it for a moment."""
        self.received_at = time.time()

    def icon_look(self, now: float) -> tuple[str, int]:
        """(look, the dot's radius) for the menu-bar icon at *now*."""
        if now - self.received_at < self.RECEIVED_S:
            return "received", 0
        state = self.state or "starting"
        if state in self.LISTENING:
            return state, self.BREATH[int(now / 0.3) % len(self.BREATH)]
        return state, 0

    def set_state(self, state: str) -> None:
        if state == self.state or self.icon is None:
            return
        self.state = state
        report_state(state)  # the widget's tick paints the icon, on the main thread

    def _paint_icon(self) -> None:
        look = self.icon_look(time.time())
        if look[0] != self.painted[0]:
            self.icon.title = self.TIPS[look[0]]
        self.painted = look
        self.icon.icon = self._image(*look)

    def sync_icon(self) -> None:
        """macOS: AppKit may only be used from the main thread, where Tk runs, so the
        menu-bar icon is shown and repainted from the widget's frame loop."""
        if self.icon is None or self.done:
            return
        if not self.icon.visible:
            self.icon.visible = True
        if self.painted != self.icon_look(time.time()):
            self._paint_icon()

    def _events(self) -> None:
        """Follow the server's state (Pilot, vision, restart)."""
        vision = False
        client = httpx.Client(timeout=5)  # one kept-alive connection, not one per poll
        while True:
            try:
                d = client.get(
                    f"{API}/v1/solomon/events", params={"client": "desktop"}
                ).json()
                self.voice_setup_open = bool(d.get("voice_setup_open"))
                vision = bool(d.get("vision_on"))
                float_hud(vision and bool(d.get("vision_mini")))
                self.pilot = (
                    (d.get("pilot_status") or "ready") if d.get("pilot_on") else ""
                )
                self.pilot_info = {
                    k: d.get(f"pilot_{k}") or 0 for k in ("step", "since", "took")
                }
                if d.get("quit_at", 0) > self.started:  # "Solomon, quit"
                    self._leave(0)
                if d.get("restart_at", 0) > self.started:  # "Solomon, restart yourself"
                    self._leave(3)
            except Exception:
                pass
            # the float and Pilot's pill follow quickly
            time.sleep(1 if vision or self.pilot else 2)

    def _leave(self, code: int) -> None:
        """Finish speaking, stop the services this app started, and exit. With 0 the
        watchdog ends too (quit); any other code makes it start a fresh copy, which
        starts the server again on the current code (restart).
        ponytail: a server this app didn't start keeps running its old code."""
        end = time.time() + 15
        while self.mouth.speaking and time.time() < end:
            time.sleep(0.2)
        log.info("Quitting on request" if code == 0 else "Restarting on request")
        if code == 0:
            close_hud()
        stop_services()
        stop_server()
        os._exit(code)

    def _set_pilot(self, on: bool) -> None:
        try:
            r = httpx.post(f"{API}/v1/solomon/pilot", params={"on": on}, timeout=5)
            self.pilot = ("ready" if r.json().get("on") else "") if r.is_success else ""
            self.mouth.say(r.json().get("say", ""))
        except Exception:
            log.warning("Couldn't switch Pilot mode", exc_info=True)

    def _toggle(self, key: str):
        def fn(_icon, _item):
            self.s[key] = not self.s[key]
            save_settings(self.s)
            if key == "listening" and not self.s[key]:
                self.mouth.stop()

        return fn

    def _set_mic(self, name: str):
        def fn(_icon, _item):
            self.s["mic"] = name
            save_settings(self.s)
            self.ears.restart.set()

        return fn

    def menu(self):
        import pystray
        from pystray import MenuItem as Item

        mics = [
            Item(
                n,
                self._set_mic(n),
                checked=lambda _i, n=n: self.s["mic"] == n,
                radio=True,
            )
            for n in list_mics()
        ]
        return pystray.Menu(
            Item("Solomon", lambda *_: open_hud(), default=True),
            Item(
                "Floating widget",
                lambda *_: self.toggle_widget(),
                checked=lambda _i: self.s.get("widget", True),
            ),
            Item(
                'Listening ("Solomon")',
                self._toggle("listening"),
                checked=lambda _i: self.s["listening"],
            ),
            Item(
                "Private voice (offline system voice)",
                self._toggle("private_voice"),
                checked=lambda _i: self.s["private_voice"],
            ),
            Item("Microphone", pystray.Menu(*mics)),
            Item(
                "Open at login",
                lambda *_: set_autostart(not autostart_on()),
                checked=lambda _i: autostart_on(),
            ),
            Item(
                "Pilot mode (I drive the Mac)",
                lambda *_: self._set_pilot(not self.pilot),
                checked=lambda _i: bool(self.pilot),
            ),
            pystray.Menu.SEPARATOR,
            Item("Quit Solomon", self.quit),
        )

    def toggle_widget(self) -> None:
        self.s["widget"] = not self.s.get("widget", True)
        save_settings(self.s)
        if self.icon is not None:  # the tray menu's tick follows the orb's own menu
            self.icon.update_menu()

    def quit(self, icon, _item) -> None:
        self.mouth.stop()
        self.done = True
        icon.visible = False  # it goes now; the widget's next tick ends the Tk loop
        icon.stop()
        # Quit means gone: the server (killed if it won't go), and should the loop
        # not come round again, the orb too.
        threading.Timer(3.0, os._exit, args=(0,)).start()
        threading.Thread(target=self._close_down, daemon=True).start()

    def _close_down(self) -> None:
        close_hud()
        stop_services()
        stop_server()
        os._exit(0)

    def _boot(self) -> None:
        self.set_state("starting")
        ensure_services()
        self.brain.recall()
        threading.Thread(
            target=self._events, daemon=True, name="solomon-events"
        ).start()
        threading.Thread(target=self.ears.run, daemon=True, name="solomon-ears").start()
        # Said once it can hear: "online" was spoken while the speech models were
        # still loading on every core, the moment its voice crackled most, and
        # before the name would be heard.
        self.ears.ready.wait(120)  # the icon shows "starting" until then
        self.mouth.say("Solomon online.")
        if not voice_id.PRINT.exists() and not self.s.get("voice_id_notice"):
            # Said once: until a voiceprint is learned, anyone in the room is obeyed.
            self.mouth.say(
                "Voice ID isn't set up yet, so I'll answer anyone's voice until you "
                "set it up in my window."
            )
            self.s["voice_id_notice"] = True
            save_settings(self.s)

    def run(self) -> None:
        import pystray

        # Tk must make the NSApplication before pystray asks for it, and the
        # status item lives on Tk's main loop (run_detached), shown by sync_icon.
        widget = Widget(self)
        self.icon = pystray.Icon(
            "solomon",
            self._image("starting", 0),
            "Solomon: starting up",
            self.menu(),
        )
        threading.Thread(target=self._boot, daemon=True, name="solomon-boot").start()
        self.icon.run_detached(setup=lambda _icon: None)
        widget.run()


def watchdog() -> None:
    """Run the app in a child process and start it again if it crashes.

    The audio and tray libraries are native code; a crash there can't be caught
    in Python. Quit from the tray exits with 0 and ends this too.
    """
    args = [a for a in sys.argv[1:] if a != "--child"]
    crashes: list[float] = []
    child: list[subprocess.Popen] = []

    def end(
        signum, _frame
    ) -> None:  # logout, `kill`: take the app and its server along
        import psutil

        for p in child:
            try:  # the server and helpers too: the child may not get to run its handler
                kids = psutil.Process(p.pid).children(recursive=True)
            except psutil.Error:
                kids = []
            for k in kids:
                k.terminate()
            p.terminate()
        sys.exit(0)

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGHUP, end)
    while True:
        child[:] = [
            subprocess.Popen(
                [sys.executable, "-m", "solomon.solomon_desktop", "--child", *args]
            )
        ]
        rc = child[0].wait()
        if rc == 0:
            return
        now = time.time()
        crashes = [t for t in crashes if now - t < 300] + [now]
        log.error("Solomon desktop exited with code %#x; restarting", rc & 0xFFFFFFFF)
        if len(crashes) > 5:  # crashing over and over: stop instead of looping forever
            log.error("Solomon desktop keeps crashing; giving up")
            return
        time.sleep(3)


def _single_instance() -> bool:
    """Claim the one-copy lock (a file lock)."""
    from solomon import solomon_desktop_mac as desktop_mac

    return desktop_mac.single_instance(HOME_DIR / "desktop.lock") is not None


def _first_run() -> bool:
    """Voice ID was never set up and the window wasn't opened for it yet: open it
    once, where the setup starts by itself."""
    s = load_settings()
    if voice_id.PRINT.exists() or s.get("hud_shown"):
        return False
    s["hud_shown"] = True
    save_settings(s)
    return True


LOG_BYTES, LOG_KEEP = 1_000_000, 2  # per file, and how many old ones stay


def private_log(path: Path) -> logging.Handler:
    """A log only its owner can read, that starts a new file at 1 MB and keeps two
    old ones: it holds what was said to Solomon."""
    from logging.handlers import RotatingFileHandler

    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)
    return RotatingFileHandler(path, maxBytes=LOG_BYTES, backupCount=LOG_KEEP)


def main() -> None:
    HOME_DIR.mkdir(exist_ok=True)
    logging.basicConfig(
        handlers=[private_log(HOME_DIR / "desktop.log")],
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line per 4-second poll
    if "--child" not in sys.argv:
        watchdog()
        return
    # One copy only (a second one would answer every question twice).
    if not _single_instance():
        if "--open" in sys.argv:  # already running: the shortcut just opens the window
            open_hud()
            time.sleep(3)
        return
    load_env()
    if "--open" in sys.argv or _first_run():
        open_hud()  # else the orb alone shows Solomon is there; click it for the window
    # Stopped from outside (the watchdog, logout): stop the server too.
    signal.signal(signal.SIGTERM, lambda *_: (stop_services(), os._exit(0)))
    try:
        SolomonApp().run()
    except Exception:
        log.exception("Solomon desktop crashed")
        raise


if __name__ == "__main__":
    if "--check" in sys.argv:  # quick self-check, no mic or tray
        assert (
            _WAKE_PREFIX.sub("", "Hey Solomon, what's the time?").strip()
            == "what's the time?"
        )
        assert (
            _WAKE_PREFIX.match(" He Solomon")
            and _WAKE_PREFIX.match("Salomon.")
            and not _WAKE_PREFIX.match("Solomonic light")
        )
        assert _HALLUCINATION.match("Thank you.") and not _HALLUCINATION.match(
            "thank you for the help"
        )
        assert _STOP.match("stop") and not _STOP.match("stop the music")
        print("mic:", pick_mic(""), list_mics())
        print("desktop checks ok")
    else:
        main()
