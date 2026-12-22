# Backend

FastAPI service. See the repository README for setup and configuration.

| Module | Role |
|---|---|
| `app/main.py` | Websocket endpoint, sessions, frame pump, capacity limit |
| `app/agent.py` | Agent loop, inbox, interruptions, pause and resume, narration |
| `app/tools.py` | The six tools, commit safeguard, action log |
| `app/browser.py` | Playwright host, per-session context, overlay, screencast |
| `app/observe.py` | Turns a page into a numbered list of controls |
| `app/llm.py` | Prompt, Anthropic client, rate gate, scripted stand-in model |
| `app/speech.py` | Speech detection, Whisper, Piper, echo control |
| `app/models.py` | Settings, pack definition, websocket messages |
| `packs/espocrm/` | Target application: routes, selectors, knowledge |
