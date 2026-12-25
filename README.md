# Solomon

Solomon controls your computer by voice. Say "Solomon", then what you want done:
open an app or a site, click a button, type into a field, press keys, change the
volume or brightness, find a file. Say "pilot mode" and an AI cursor does a longer
job step by step while you watch. A floating orb shows when it listens, thinks and
speaks; click it for the HUD window, which shows what it heard, said and did, takes
typed requests, and holds the settings. The HUD has no microphone or voice of its
own: the desktop app is the one assistant.

<img src="assets/pilot-demo.gif" alt="Pilot mode: an AI cursor clicks Calculator's buttons by itself and gets 42, then 56" width="400">

It runs on macOS. The server answers this computer only
(`127.0.0.1`). What you say goes to the AI provider you choose; the screen is read
on your computer when it can be.

## Start it

You need Python 3.11, Node 22 or later (only to build the HUD), and optionally [Ollama](https://ollama.com)
for the local fallback model and screen reading (`ollama pull qwen3.5:2b`).

```bash
python3.11 -m venv .venv && .venv/bin/pip install -e .
cd frontend && npm install && cd ..
```

Then build the app once with `make app` and open **Solomon** from Applications.
macOS asks for the microphone the first time. Allow Solomon in System Settings >
Privacy & Security > Accessibility (to click and type) and Screen Recording (to
see the screen); the first volume or key command asks for Automation.

Solomon.app is a small launcher that runs this folder's code, so the code can
change without a rebuild. It is signed without a certificate: macOS ties the
permissions to that exact build, and `make app` rebuilds only when the launcher
itself changed (it says so, and macOS then asks again). Moving this folder needs
`make app` again. For development, `.venv/bin/python -m solomon.solomon_desktop
--open` runs it without the app; the permissions are then Terminal's or Python's.

The desktop app starts the server, puts an icon in the menu bar and the orb on screen. Right-click the orb or click the icon for
options, including Open at login. The HUD is built once (`npm run build`, done for
you when the build is missing or older than `frontend/`) and served by Solomon's
own server at `http://127.0.0.1:8000/solomon`, so no Node runs while Solomon does.
Click the orb to open it. Whisper and the screen-reading model load the first time
they are needed; the screen model unloads after 5 idle minutes
(`SOLOMON_VISION_KEEP`).

## Voice ID: only your voice

On the first run the HUD opens Voice ID setup: read three short lines and Solomon
learns your voice. From then on it obeys only you: the wake word and
every "yes" need your voice (a short "stop" is always heard). Until it is set up,
Solomon answers anyone's voice, says so once, and the HUD's System panel shows
"Voice ID: Off". To set it up later or start over, open Settings > Your voice, or
say "Solomon, learn my voice".

Saying "Solomon" is your decision: "Solomon, empty the trash" clicks Empty Trash
and the site's own "Are you sure?" without a question, and answers "Done". There
is no limit on steps; it stops only when it is getting nowhere or repeats the
same click. Each time Solomon reads a window it is also shown a picture of it
with every item's number drawn on, so it sees what a list of names cannot say (an
open menu, a drop-down, whether its last click worked), and clicks by number or
by the words written on the thing. Those pictures are kept, newest 300, in
`~/.openjarvis/pictures`, each named by its time and listed in the action log,
to compare a wrong click with what it saw (`SOLOMON_KEEP_PICTURES=0` keeps
none; `SOLOMON_PICTURES=0` sends none). No picture is taken of a window with a
password field. Three things
still wait for a yes: spending money, opening a website you did not name (a page
can ask for one), and a request that itself said "don't". Then it asks a short question that
names only the action and the button ("Click Delete all spam messages now? Say my name,
then yes or no."). Every request starts with "Solomon", an answer too: say
"Solomon, yes". Nothing said without the name is acted on, so a call, a video or
the room's talk can't answer for you; a short "stop" while it speaks only
silences it. Only a yes runs it ("yes", "yeah", "yep", "go ahead", "do it"); a spoken
"okay" or "sure" is not one, since speech-to-text writes those from background
noise. Anything else cancels it, and so does saying "cancel" or "stop", or 45
seconds without an answer. The yes clicks that very button in that very window,
wherever it has moved, or nothing if it is gone.

The same question comes before Enter where it would send, post or submit (a
message box, a form) or run a command (a terminal), and before Delete outside a
text box. Typed text never presses Enter itself. One list holds the words that
make a button ask first: `src/solomon/server/risk.py`.

Before the pointer clicks, Solomon checks that the spot is the control it means:
with another app's window or a banner's button on top of it, nothing is clicked and
it says what is in the way. Text is only typed once the text cursor is seen in the
field named.

## Choosing a voice

Solomon speaks with a natural Edge neural voice (Andrew by default). Open the HUD,
then Settings > Voice, and press play to hear each one:
Andrew, Brian, Ava, Emma (American), Oliver and Hollie (British). "Private voice" in the menu-bar menu
speaks offline with the system voice instead: on a Mac, the best English voice
installed (a Premium or Enhanced one from System Settings > Accessibility > Spoken
Content sounds far better than the built-in Samantha; `SOLOMON_SAY_VOICE` picks
another). When the online voice doesn't answer within 4 seconds, the offline one
takes over for a minute, so an answer is never silent and never changes voice
sentence by sentence.

What Solomon keeps: `desktop.log` and the action log are readable by you alone,
and the log starts a new file at 1 MB. It holds what you said to Solomon after the
wake word, never the room's other talk, the text Solomon typed, or what it read on
a page or in a document.

## The keys file

Create `~/.openjarvis/cloud-keys.env`. It lives outside the repo and is
never logged.

```ini
# The AI that answers: deepseek, gemini, openai, claude, glm, openrouter, nvidia or custom
SOLOMON_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-...
```

Each provider reads its own key: `GEMINI_API_KEY`, `OPENAI_API_KEY`,
`ANTHROPIC_API_KEY`, `ZAI_API_KEY`, `OPENROUTER_API_KEY` or `NVIDIA_API_KEY`
(`custom` reads `SOLOMON_API_BASE` and `SOLOMON_API_KEY`). `SOLOMON_BRAIN_MODEL`
picks a model other than the provider's default. Without a provider, Solomon
answers with the local Ollama model, without tools, and says so when that isn't
running either.

Optional settings in the same file: `SOLOMON_LOCAL_MODEL` (default `qwen3.5:2b`),
`SOLOMON_VOICE` (the default voice), `SOLOMON_STT_LANGUAGE` and
`SOLOMON_REPLY_LANGUAGE`.

## Chrome and Firefox: Solomon's extension

With its extension in the browser, Solomon works in a page as the page itself is built:
it lists the page's real controls, a click lands on the control it names, typing
goes into the field it names, and a file reaches a post with no file window. It
needs neither Accessibility nor Screen Recording for that. The extension has no AI
of its own: it only does what the Solomon app on this Mac asks, in the tab you have
in front, or, from the command line, in Chrome tabs you are not using.
Everything outside the browser's pages (other apps, the browser's own tabs
and menus) still goes through the Mac, as before, and so does a browser without the
extension.

### In Chrome

Install it once:

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. Press **Load unpacked** and choose this repo's `extension` folder.
3. Press **Details** on Solomon and turn on **Allow access to file URLs**, so it
   can attach your files.

While Solomon works in a tab, Chrome shows "Solomon started debugging this
browser" above the page. That is how its clicks and keys reach the page as real
ones; it goes away two minutes after the last step. Closing that bar stops the step
under way.

### In Firefox

1. Run `make firefox`. It puts the extension together in `build/firefox`.
2. Open `about:debugging#/runtime/this-firefox` and press **Load Temporary Add-on**.
3. Choose `build/firefox/manifest.json`.

Firefox keeps an extension loaded this way until it quits. To keep it for good, have
Mozilla sign `build/solomon-firefox.xpi` (free, "On your own" at
[addons.mozilla.org/developers](https://addons.mozilla.org/developers/)) and open the
signed file in Firefox.

Firefox gives an extension no debugger, so clicks and keys are made in the page
itself. Nearly every page takes them; a few differences remain:

- A page that opens a new window from its own script may have it blocked.
- A site that only accepts real mouse and keyboard input ignores them: use Chrome.
- A file goes to the page as its bytes, up to 100 MB at once.

## The company's jobs

Solomon can do a job from the company folder, as Screen Pilot does: "Solomon, do
job 2", "Solomon, resume job 3". In the keys file, `SOLOMON_COMPANY_FOLDER` names
the folder with `START HERE.md`; `SOLOMON_COMPANY_READ` names other folders it may
read, and `SOLOMON_COMPANY_FILES` folders it may attach files from (commas
between). Solomon reads START HERE and the pages it names, follows the job's steps
in Chrome, and writes `Work log.md` and `Media Library/Published videos.md` in the
formats Screen Pilot writes. `SOLOMON_COMPANY_PUBLISHED` names another place for the
list of published videos. What it reads there goes to the AI provider.

## Stop it

Choose **Quit Solomon** in the menu-bar (tray) icon's menu. It stops the server it
started; close the HUD window like any other. "Listening" in the same menu closes
the microphone without quitting (macOS's orange dot goes out). If it was started from a terminal, Ctrl+C
there stops it too.

## Without the orb

`.venv/bin/solomon serve` runs the server alone, with the built HUD at
`http://127.0.0.1:8000/solomon`. For work on the HUD itself, `.venv/bin/solomon gui`
runs Vite's dev server with hot reload at `http://localhost:5173/solomon`.

## From a command line

The same eyes and hands without the voice or the AI model: for you, or for an AI
agent that can run commands and look at a picture, such as Claude Code. It costs no
tokens of Solomon's own.

Solomon's server must be running: open the app, or run `.venv/bin/solomon serve`,
which has no microphone. macOS gives Accessibility and Screen Recording to the app
that started the server (Solomon, or the terminal app you ran `serve` in).

```bash
.venv/bin/solomon open Finder
.venv/bin/solomon look Finder             # the window's items, numbered, and a picture's path
.venv/bin/solomon click 5                 # an item by its number, or by its exact name
.venv/bin/solomon click "the star" --at 310,95   # no number: its spot in the picture
.venv/bin/solomon type "Hello" --field 7        # --replace swaps the old text
.venv/bin/solomon keys cmd+s
.venv/bin/solomon look chrome             # the page in Chrome, through the extension
.venv/bin/solomon look firefox            # the page in Firefox
.venv/bin/solomon open ebay.com           # a tab of its own, behind yours; the answer names it
.venv/bin/solomon look tab:ebay           # that tab, while you use another
.venv/bin/solomon click 5 --app tab:ebay  # every step in a tab names it
.venv/bin/solomon show tab:ebay           # bring it to the front
.venv/bin/solomon look tab:x.com/home     # a tab already open, by its address
.venv/bin/solomon look browser            # the one last looked at
.venv/bin/solomon save-image 12 --folder Documents
.venv/bin/solomon attach ~/Desktop/picture.png   # a file for the page, or its open file window
.venv/bin/solomon answer cancel                  # or ok: the box the page has open
```

A command without `--app` works in the window last looked at. Look again after a step
that changed the window: its numbers are new. In a Chrome tab, every step names its tab
with `--app`, and none falls back to the one in front.

Several AI sessions can work at once, each in its own tab. A session's tabs are its own:
another session's step in one is refused, until it has been left alone for 30 minutes.
Claude Code's sessions are told apart by themselves; for any other program, set
`SOLOMON_SESSION` to a name of its own. Work outside Chrome's tabs shares one mouse and
keyboard, so it takes turns. Anything that spends money is not done;
it says so and leaves it to you.

In Claude Code, "use the Solomon CLI" starts it in any project once the skill is linked:

```bash
mkdir -p ~/.claude/skills && ln -s ~/sites/solomon-seraph/skills/solomon-cli ~/.claude/skills/
```

## Check it

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests
.venv/bin/python -m pytest -q -n 4 tests
cd frontend && npm test && npm run build
```

The tests stub the AI provider, so they need no keys and spend no tokens.

## Credits

Solomon is a fork of [Open Ultron](https://github.com/codeWithNitish01/OpenUltron)
by Nitish, which is built on [OpenJarvis](https://github.com/open-jarvis/OpenJarvis)
by the OpenJarvis authors at Stanford's Hazy Research and Scaling Intelligence Lab
(Jon Saad-Falcon, Avanika Narayan, Robby Manihani, Tanvir Bhathal, Herumb Shandilya,
Hakki Orhun Akengin, Gabriel Bo, Andrew Park, Matthew Hart, Caia Costello, Chuan Li,
Christopher Ré and Azalia Mirhoseini; paper: "OpenJarvis: Personal AI, On Personal
Devices", arXiv:2605.17172). From Open Ultron, Solomon keeps the voice assistant,
Pilot and computer control; from OpenJarvis, the server and speech layers.

Voice ID uses the [WeSpeaker](https://github.com/wenet-e2e/wespeaker) ResNet34
speaker model trained on VoxCeleb (CC BY 4.0), run locally with onnxruntime.
Pilot mode's one-command-per-line design was inspired by
[Freefall](https://github.com/walidboulanouar/freefall) (MIT) by Walid Boulanouar.

Solomon is an independent project, not affiliated with or endorsed by the
OpenJarvis authors or Stanford University. See [NOTICE](NOTICE) and
[LICENSE](LICENSE) (Apache 2.0).
