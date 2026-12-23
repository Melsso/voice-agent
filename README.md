# Voice agent for EspoCRM

A voice-driven browser agent. You talk to it, and it operates the public EspoCRM demo
(https://demo.us.espocrm.com/) in a real browser that you watch. It opens the new-contact
form, fills it in while it speaks, reads the values back, saves, opens the saved record when
asked, and explains what it did. You can interrupt it at any point: correct a name before it
saves, ask a question midway, pause it, or stop it.

More documents:

- [LIMITATIONS.md](LIMITATIONS.md): what does not work, and why.
- [TECHNICAL.md](TECHNICAL.md): design choices, the benchmark, and where the design falls short.

## Try it

Open the demo link that came with this repository (the address changes whenever the demo is restarted, so it is not stored here), press **Start a session**, allow the microphone, and use headphones. Without
headphones the agent can hear itself. You can also type into the box instead of speaking.

Things to say:

- "Create a contact Ada Lovelace, email ada@example.com."
- While it reads the values back: "No wait, the last name is Byron."
- Midway through a task: "What are you doing right now?"
- After the save: "Open the contact you just created." Then: "What did you do?"
- "Create a contact Ada." It should ask for the last name.
- "Delete this contact." Say "stop" at the confirmation to keep it.

The agent works on contacts only: create, find, open, edit and delete. It can describe other
screens of the CRM, but it will not operate them.

## Sessions

- One visitor at a time. If a session is running, the page offers to take it over. Taking over
  gives you the same browser, conversation and screen, and disconnects the previous visitor.
  If the agent was in the middle of a task it is paused, and you press resume.
- A session lasts 10 minutes.
- The CRM demo is shared with other visitors, and the agent can delete any contact in it.

## How it works

- One FastAPI process serves the web interface and one websocket (`/ws`).
- Each session gets an isolated headless Chromium context that is logged in to the demo. The
  page is streamed to the interface as JPEG frames. An overlay in the page draws a cursor and a
  caption for every action.
- A language model (Anthropic API) drives the page through nine tools: `observe`, `click`,
  `fill`, `select`, `choose`, `unset`, `goto`, `commit` and `action_log`. One tool call per
  turn. Every action carries a short sentence that is spoken before the action runs.
- Speech runs on the server, so it works in any browser. The browser detects speech and sends
  audio clips. Whisper transcribes them, and Piper speaks the replies. The two models run in
  separate worker processes. With `AGENT_VOICE=off` the app is text only.
- Saving is guarded. `commit` is the only way to press Save or Create. It speaks a read-back of
  the values and then waits a short stop window. Silence or a plain "yes" saves. Anything else
  cancels the save. Deleting a contact uses the same window on its final click.
- The agent only says something was saved when the page confirms it: the address becomes the
  record's page.

Details and the reasons for these choices are in [TECHNICAL.md](TECHNICAL.md).

## Requirements

- Python 3.11 with [uv](https://docs.astral.sh/uv/)
- Node 22
- Chromium for Playwright
- About 300 MB for the speech models
- An Anthropic API key for the real model (optional, see below)
- `cloudflared` only for a public link

Developed on macOS. Speech uses the Apple GPU when available and falls back to the CPU.
`run_demo.sh` assumes macOS and Homebrew, and skips the keep-awake step if `caffeinate` is
missing.

## Setup

```bash
cd backend
uv sync
uv run playwright install chromium
cd ../ui && npm ci && npm run build
cd .. && bash setup_voice.sh
```

## Run

```bash
cd backend
uv run python -m app.main
```

Open http://127.0.0.1:8000 and press Start. Microphone access needs `localhost` or HTTPS.

### Model

Put the key in `backend/.env`:

```
ANTHROPIC_API_KEY=sk-ant-...
```

The default model is `claude-haiku-5-5`, which is the model the benchmark was run on. Change it
with `AGENT_LLM_MODEL`. Without a key the app uses a scripted stand-in that understands two
requests: `create a contact First Last [email]` and `what did you do`. `AGENT_LLM=fake` forces
the stand-in.

### Public link

```bash
bash run_demo.sh
```

This builds the interface, starts the server, keeps the computer awake, and opens a free
Cloudflare quick tunnel. It prints a `https://...trycloudflare.com` address that changes on every
start. The link works only while the computer is on and the script is running.

## Spending and abuse limits

Model calls are counted in memory and reset when the server restarts:

- 400 calls in total, then the model stays off for everyone until a restart.
- 200 calls per day across all visitors, then the scripted stand-in answers until midnight.
- 100 calls per visitor per day, and 80 per visitor per hour.
- 200 calls per rolling hour as a last-resort tripwire.

When a limit stops the model, a banner says so. The stand-in can only create a contact and say what it
did. A per-address limiter blocks floods of page loads and connections. Set a spending limit
in the Anthropic console as well: the in-memory limits do not survive a restart.

## Configuration

Environment variables, all prefixed `AGENT_` (or put them in `backend/.env`):

| Variable | Default | Meaning |
|---|---|---|
| `HOST`, `PORT` | `127.0.0.1`, `8000` | Where the server listens |
| `PACK` | `espocrm` | Which target application pack to load |
| `LLM` | `auto` | `auto` uses the API when a key exists, `fake` forces the stand-in |
| `LLM_MODEL` | `claude-haiku-5-5` | Anthropic model |
| `LLM_MAX_TOKENS` | `1024` | Output limit per model call |
| `LLM_CALLS_PER_HOUR` | `200` | Global tripwire: model calls per rolling hour |
| `TOTAL_CALLS` | `400` | Model calls in total, until a restart |
| `DAILY_CALLS` | `200` | Model calls per day across all visitors |
| `VISITOR_CALLS_PER_DAY` | `100` | Model calls per visitor per day |
| `VISITOR_CALLS_PER_HOUR` | `80` | Model calls per visitor per rolling hour, then locked until midnight |
| `MAX_TOOL_CALLS` | `40` | Tool calls per task |
| `SESSION_TTL_S` | `600` | Session length in seconds |
| `STOP_WINDOW_S` | `1.0` | Seconds the agent waits for an objection after a read-back |
| `GUARD` | `true` | Per-address limits on page loads and connections |
| `VOICE` | `server` | `server`, or `off` for text only |
| `STT_DEVICE` | `auto` | `mps`, `cpu`, or `auto` (Apple GPU first, CPU fallback) |
| `STT_MODEL` | `small.en` | Whisper model |
| `TTS_VOICE` | `backend/voices/en_US-lessac-medium.onnx` | Piper voice file |
| `SCREENCAST_QUALITY`, `SCREENCAST_MAX_FPS` | `60`, `10` | Browser stream quality and frame rate |
| `VISUAL_LEAD_MS` | `300` | Pause between showing the cursor and acting |

## Tests

```bash
cd backend
uv run ruff check && uv run mypy . && uv run pytest
cd ../ui
npm run lint && npm run typecheck && npm run format:check && npm run build
```

`backend/tests/e2e.py` drives a running server over the websocket. It is the older,
protocol-level suite, and the multi-session tests are skipped because the app now has a single
session with takeover. `backend/tests/MANUAL.md` lists what needs a human: voice, echo,
takeover and the public link.

## Benchmark

`benchmark/benchmark.py` plays a reviewer with typed messages. It runs eight scenarios in fresh
sessions: create, open and explain; correct a name during and after the read-back; a question
midway; a missing last name; unsupported requests; delete then stop; and a duplicate contact.
It checks what the agent did against what the server reported, and writes a report and the
full traces. The scenarios, checks and results are described in [TECHNICAL.md](TECHNICAL.md).

Run it against a separate server with raised limits, so it does not use the real call budget:

```bash
cd backend
AGENT_TOTAL_CALLS=450 AGENT_DAILY_CALLS=450 AGENT_VISITOR_CALLS_PER_DAY=450 \
AGENT_VISITOR_CALLS_PER_HOUR=450 AGENT_LLM_CALLS_PER_HOUR=450 \
AGENT_SESSION_TTL_S=900 uv run python -m app.main
# in a second terminal
uv run python ../benchmark/benchmark.py --runs 3 --label haiku-5-5
```

The benchmark spends real API calls (roughly 110 per round of all scenarios). Restart the server
normally afterwards. `--playback instant` skips simulated speech time. `benchmark/fill_doc.py`
writes the results section of `TECHNICAL.md` from a results file.

## Crawl

`crawl/crawl.py` opens the public demo, reads the navigation, and for each screen records the list
columns, filters, record menu and create form (fields, required marks, dropdown options). It
never saves anything. The result is a map that the pack adds to the agent's knowledge, so it can
describe screens it does not operate.

```bash
cd backend
uv run python ../crawl/crawl.py
uv run python ../crawl/compare.py packs/espocrm/map.json ../crawl/map.new.json
cp ../crawl/map.new.json packs/espocrm/map.json
```

`crawl.py` writes `crawl/map.new.json` so that a crawl never overwrites the installed map.
`compare.py` shows what changed and how much of the map fits in the agent's prompt. Without
`map.json` the agent runs on its built-in knowledge only.

## Layout

```
backend/app/       server, agent loop, tools, browser, page observation, model, speech
backend/packs/     per-application configuration and the crawled map (espocrm)
backend/tests/     unit tests, end-to-end client, manual checklist
ui/                React interface: screen, conversation, controls, voice
benchmark/         scenario benchmark, result files, doc filler
crawl/             interface crawler and map comparison
run_demo.sh        public demo through a Cloudflare tunnel
setup_voice.sh     one-time speech model download
```
