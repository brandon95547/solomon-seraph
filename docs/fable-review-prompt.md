Review Solomon and make it better: a full review of the system, then a list of improvements for me to approve before anything is built.

**What it is.** Solomon (`~/sites/solomon`, branch `main`, local git only, never pushed) is my voice assistant that controls my Mac: I say "Solomon" and what I want done, and it opens apps, clicks, types, uses menus and, in Pilot mode, works through a longer job step by step. It started as a fork of Open Ultron (codeWithNitish01/OpenUltron, built on Stanford's OpenJarvis), renamed and ported to macOS, then cut down to computer control only. Read `README.md`, `NOTICE`, `docs/adr/` (0001 desktop control backends, 0002 computer control only) and `git log` first. My Mac is an Intel MacBook on macOS 14 with no Homebrew. The AI brain is DeepSeek through `~/.openjarvis/cloud-keys.env` (never print the key).

**What matters to me, in order:**
1. Clicks land on exactly the right thing, every time.
2. Speed: each step and each answer is fast.
3. Few bugs.
4. A clear, natural voice.
5. Light on my Mac: little memory and CPU, nothing running that isn't needed.

Performance over looks, but keep the violet orb.

**Where it stands (measured 2026-12-22):**
- **Footprint:** 5 processes, about 1,060 MB of memory (was 1,907 MB), 3.3% of one core idle (was 11%), listening 4.3 s after start.
- **Click speed:** a checked Calculator click takes 150 ms.
- **Tests:** 608 pass, with the AI stubbed.
- **Known open points:**
  - the listening process holds about 940 MB, mostly two Whisper models;
  - screen reading of unlabeled icons needs Ollama or a vision key, and neither is installed;
  - the text recognition uses `CGWindowListCreateImage`, which macOS 15 removed;
  - the orb is soft on Retina, because Tk draws at one pixel per point;
  - real Gmail and a full Pilot run with the real model are untested;
  - Windows was not run.

**Review it against how a professional Mac developer builds an app like this today.** Look up Apple's current guidance and what experienced Mac developers do now, rather than web-app habits, and cite what you find. Judge at least:
- **Structure and the right stack:** is Python plus Tk plus a Chrome window the right foundation, or should parts be native (Swift/SwiftUI, `MenuBarExtra`, a small native helper for Accessibility, input and screen capture)? Say what each choice costs and gains in accuracy, speed, memory and upkeep, and propose a step-by-step path. No rewrite in one go.
- **Packaging and trust:** a real `.app` bundle, code signing, notarization and the hardened runtime. Permission prompts (Accessibility, Screen Recording, Microphone) with usage strings, granted to Solomon itself, not to the Python binary.
- **Lifecycle:** starting at login (`SMAppService`), the menu-bar app conventions, single instance, clean quit, crash recovery, and logging (`os_log` / unified logging).
- **Energy and memory:** App Nap, timers, audio capture, model sizes and lazy loading, and the ScreenCaptureKit replacement for the removed capture call.
- **Accessibility automation:** today's best practice for driving other apps (AX API, AX observers instead of polling, Chrome's accessibility tree), compared with Agent S, Cua and Peekaboo, which use the accessibility tree as text with refs, AX actions first and vision as a fallback.
- **Hearing and voice:** on-device options (Apple's Speech framework, Whisper variants, wake-word engines), echo cancellation (Voice Processing I/O), and TTS quality and latency.
- **Code health:** structure, duplicated logic, dead code, tests, CI, and my global rules in `~/.claude/CLAUDE.md` (one home for everything, small modules, no secrets in code, checks before done).

**How to work:**
- Read the code before judging it, and measure instead of guessing. `/private/tmp/claude-501/s/342635479738/scratchpad/bench/measure.sh` starts Solomon and records processes, memory, idle CPU and start-up time; it may be gone after a reboot, so recreate it if needed.
- Keep live DeepSeek calls to a handful, only where truly needed, since they cost me tokens. Test with a stubbed model.
- Don't open my Gmail or other signed-in sites; use your own test pages.
- Don't push anything.

**What I want back:**
1. Your findings, worst first, each with the evidence.
2. A ranked list of improvements, each with what it gains (in numbers where you can), its cost and its risk.
3. The path you recommend, in steps that each leave Solomon working.

Then stop and wait for my go-ahead before building.
