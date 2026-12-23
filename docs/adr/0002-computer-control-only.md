# 2. Solomon does computer control only

## Context

Solomon is a fork of Open Ultron, which is built on the OpenJarvis framework. It
carried far more than its job: a phone app, chat channels (Telegram, WhatsApp),
mail, calendar, reminders, weather and web search, memory, a bug bounty mode, a
self-editing mode, crypto mining, analytics, donation prompts, and the whole
OpenJarvis framework (agents, engines, evals, learning, skills, a Rust security
layer, a Tauri desktop shell). Most of it was never imported by the desktop app
or the server, yet it was installed, tested and, in places, started at boot (the
reminder scheduler, the app-usage sampler). Every model call also went through
OmniRoute, a separate local router that had to be installed and running.

The user wants one thing: the computer controlled by voice, accurately and fast,
with a clear voice, without using memory or CPU on anything else.

## Decision

- Keep what the three entry points import (`python -m solomon.solomon_desktop`,
  `solomon serve`, `solomon gui`), found by an import walk over the source, and
  delete the rest with its tests, docs, config and dependencies.
- Kept: the desktop app (orb, tray, voice, Voice ID), the server (`server/app.py`,
  the brain's routes, speech routes, the local-only guard and owner lock), the
  computer-control modules (desktop, browser, PC, Pilot, vision, macOS system),
  the speech backends, and the HUD's Solomon page.
- The brain talks straight to the provider `SOLOMON_PROVIDER` names (PROVIDERS
  table, OpenAI-compatible), and falls back to the local Ollama model. With no
  provider and no local model, the reply is a plain sentence saying what to set.
- The brain's own tools are the computer-control ones. Mail, calendar, weather
  and searches are done on screen like any other task.
- Settings come from the environment or the keys file (`SOLOMON_*`), not
  `config.toml`.
- The package is named `solomon`; all runtime dependencies are core
  dependencies (with OS markers), so one `pip install -e .` installs the app.
  Kokoro and the cloud speech-to-text backends stay optional extras.
- The home directory stays `~/.openjarvis` (and `OPENJARVIS_HOME`), so existing
  keys files, Voice ID prints and owner keys keep working.

## Consequences

- About 2,300 tracked files and 480,000 lines are gone; the Python suite runs in
  seconds instead of minutes, and the virtualenv holds 80 packages instead of 127.
- Features outside computer control are gone for good; bringing one back means
  writing it again, not uncommenting it.
- Upstream OpenJarvis and Open Ultron changes no longer merge cleanly.
