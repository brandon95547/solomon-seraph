# 4. A Chrome tab for each session

Date: 2026-12-25

## Context

The user runs several Claude sessions at a time and wants each to work on its own site
through Solomon, while they browse in another tab. Solomon remembered one window, the
last anybody looked at, so a step without a tab could land in another session's. The
extension did one command at a time, so a slow page held up everything.

## Decision

- Every step carries its session's id. Claude Code sets `CLAUDE_CODE_SESSION_ID` for
  each session; another program may set `SOLOMON_SESSION`.
- A tab gets a short name when a session opens it or first looks at it, and belongs to
  that session (`server/browser_tabs.py`). Another session's step in it is refused. A tab
  left alone for 30 minutes is free again.
- A step in a tab must give the tab's name. There is no "last tab".
- `solomon open` from the command line opens behind the tab in front. It uses the tab
  that has the site already, unless another session is working in it.
- The app runs commands for different tabs at the same time, and those for one tab in turn.

## Why

Asking each session to remember to name its tab would hold only as long as it did. With
the id on every step, the server refuses a mistake before Chrome is asked.

Apps outside Chrome's tabs still take turns: the Mac has one mouse and one keyboard. The
names live in the server's memory; after a restart a session looks at its tab by its
address once more.
