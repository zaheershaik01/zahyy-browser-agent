# Zahyy: autonomous AI browser agent

Zahyy is a full-stack AI agent that uses a real Chromium browser the way a person does. You give it a goal in plain English. It **plans, browses, clicks, types, scrapes, reads scanned documents, fills forms and solves CAPTCHAs**, and it streams every thought, action and screenshot live to a React UI.

> React + Vite · FastAPI · WebSockets · Playwright · Gemini 3.x with automatic model + Groq failover · RapidOCR (PP-OCR) · DuckDuckGo / SearXNG / Tavily · Docker

---

## What it can do

| Capability | How it works |
|---|---|
| **Agent loop** | Observe → think → decide → act, repeated until the goal is done. Includes step limits, loop detection and re-planning on failure. |
| **Chatbot with live knowledge** | Answers from the **internet, not just training data**: searches the web, opens sources and cites them as links. |
| **Web scraping** | Converts any page into structured rows, shown as a table and exportable as CSV or JSON. |
| **Universal form filling** | Reads any form's fields (labels, placeholders, options) and fills text, dropdowns, radios, checkboxes and dates with the data you provide. Never invents personal data, and asks you when something is missing. |
| **CAPTCHA solving** | **Arithmetic** (`7 + 5 = ?`, `seven plus five`) and **alphanumeric** (`K7mP2x`). Several OCR passes vote on the answer, and math is computed locally with exact fractions, never guessed by the LLM. |
| **OCR & document AI** | Attach scanned PDFs or images in the chat. They are read in memory with open-source PP-OCR (RapidOCR, CPU-only) and never stored on disk; the agent extracts fields, answers questions, or uses the data to fill forms. |
| **Smart failover** | Gemini is primary because its free tier has far higher per-minute token limits than Groq's (8K TPM). Each provider has an ordered model list. Overloaded, rate-limited or retired models are skipped with exponential backoff, a background health check re-admits them when they recover, and when Gemini is out the agent switches to Groq automatically. A step that still fails waits briefly and retries. Switches happen silently; details go to the server log only. |
| **Human in the loop** | The agent can ask you questions mid-task, and it pauses for your approval before clicking Submit/Pay/Confirm/Delete. |
| **Safety** | Blocks localhost, private IPs and cloud metadata (SSRF guard on every request), rate limits, optional access key and isolated browser contexts per user. |

## How the agent thinks

```mermaid
flowchart LR
    U[User goal] --> O
    subgraph Loop[Agent loop]
      O[Observe<br/>page snapshot:<br/>numbered elements + text] --> T[Think<br/>evaluate last step,<br/>update plan & memory]
      T --> D[Decide<br/>one tool + arguments<br/>as JSON]
      D --> A[Act<br/>Playwright / search /<br/>OCR / CAPTCHA]
      A --> O
    end
    D -->|done| F[Final answer<br/>with sources]
    A -.->|ask_user / approval| U
```

Each step, the page is "snapshotted": every visible interactive element gets a numeric id and a short description, for example:

```
[6] <select name="state"> label="State" options=['Select state', 'Delhi', 'Karnataka', ...]
[15] <img> label="Solve the math problem" alt="math captcha"
[16] <input type="text" name="math_answer"> label="Solve the math problem" required
```

The LLM replies with one action, such as `{"name": "solve_captcha", "args": {"input_id": 16, "image_id": 15}}`. This works on **any** website, with no site-specific selectors.

### Tools available to the agent

`web_search` · `navigate` · `click` · `type` · `select` · `check` · `fill_form` · `solve_captcha` · `scroll` · `press_key` · `go_back` · `extract` · `read_document` · `ask_user` · `done`

## Architecture

```mermaid
flowchart TB
    subgraph Browser UI [React + Vite]
      Chat[Chat + agent trace] --- Live[Live browser view]
      Hist[Chat history, saved in this browser]
    end
    Chat <-->|WebSocket: thoughts, actions, screenshots| API
    Chat -->|REST: document upload| API
    subgraph Backend [FastAPI]
      API[main.py] --> Agent[agent.py<br/>loop + tools]
      Agent --> LLM[llm.py<br/>Gemini → Groq failover]
      Agent --> PW[browser.py<br/>Playwright sessions]
      Agent --> S[search.py<br/>DDG / SearXNG / Tavily]
      Agent --> C[captcha.py<br/>OCR voting + exact math]
      API --> OCR[ocr.py / documents.py<br/>PyMuPDF + RapidOCR]
      PW --> G[safety.py<br/>SSRF guard, submit approval]
    end
```

## Quick start (local)

**Requirements:** Python 3.11+ and Node 20+.

1. Copy `env.example` to `.env` and add `GOOGLE_API_KEY` and/or `GROQ_API_KEY`.
2. **Windows, easiest:** double-click **`start.bat`**. It opens the backend, then the frontend, then the app in your browser. The first run installs everything automatically. (`start-backend.bat` and `start-frontend.bat` start each part on its own.)

**Manual start.** Start the backend first, then the frontend, each in its own terminal:

```powershell
# Terminal 1: backend (run from the project folder)
cd backend
python -m venv .venv                                  # first time only
.\.venv\Scripts\python -m pip install -r requirements.txt   # first time only
.\.venv\Scripts\python -m playwright install chromium       # first time only
.\.venv\Scripts\python run.py                         # http://127.0.0.1:8765

# Terminal 2: frontend (run from the project folder; no Python environment needed)
cd frontend
npm install                                           # first time only
npm run dev                                           # open http://localhost:5173
```

> Calling `.\.venv\Scripts\python` directly means you never need to "activate" the environment. The `.venv` folder lives in `backend/`, so commands that use it must be run from there. On macOS/Linux, use `.venv/bin/python`.

Free API keys: **Google AI Studio** at <https://aistudio.google.com/apikey> (primary) · **Groq** at <https://console.groq.com/keys> (backup)

### Try these

- *"What are the most important AI announcements from the last 7 days? Cite sources."*
- *"Go to https://news.ycombinator.com and extract the top 15 stories with points and links."*
- *"Open the practice form and fill it with: Asha Rao, asha.rao@example.com, … Solve both CAPTCHAs and submit."* The built-in practice form at `/demo/form` has real arithmetic and alphanumeric CAPTCHAs and verifies the submission.
- Attach a scanned invoice: *"List every field in the attached document as a table."*

### Tests

```bash
cd backend && python -m pytest -q
```

## Deploy to the internet

The included `Dockerfile` builds the frontend and serves everything from FastAPI on one port, so there's only one service to deploy.

**Render (free, no card)**
1. Push this repository to GitHub.
2. On Render, create a free Hobby workspace for Zahyy, then *New → Blueprint* and pick the repository. `render.yaml` sets up a free Docker web service with `LOW_MEMORY=true`, which fits the 512 MB plan.
3. Enter `GOOGLE_API_KEY` and `GROQ_API_KEY` when asked (and `APP_ACCESS_KEY` if the demo should be private).
4. Free services sleep after 15 minutes idle. To keep it awake, add a free [UptimeRobot](https://uptimerobot.com) HTTP monitor for `https://<your-app>.onrender.com/api/health` every 5 minutes. One always-on service uses about 744 of the workspace's 750 free hours a month, so give each always-on project its own workspace.

Low-memory mode serves one visitor's browser at a time; others see a short "busy" message. Measured peak memory is about 360 MB.

**Larger hosts** (Oracle Cloud, Google Cloud Run, a VPS): deploy the same Dockerfile, set the same variables and leave `LOW_MEMORY=false` to serve up to 4 visitors at once. Serverless platforms such as Vercel can't keep a browser running.

> **Before going public, set `APP_ACCESS_KEY`.** A browser agent on the open internet uses your API quota and can be pointed at any site.

## Configuration

All settings are environment variables; see [env.example](env.example).

| Variable | Default | Purpose |
|---|---|---|
| `PRIMARY_PROVIDER` | `gemini` | Which provider is tried first (`gemini` or `groq`) |
| `GOOGLE_API_KEY` / `GEMINI_MODELS` | `gemini-3.8-flash, gemini-3.5-flash, gemini-3.5-flash-lite, gemini-3.1-flash-lite` | Primary models, tried in order (all accept images) |
| `GROQ_API_KEY` / `GROQ_MODELS` | `qwen/qwen3.8-27b, openai/gpt-oss-120b` | Backup models |
| `GROQ_VISION_MODELS` | `qwen/qwen3.8-27b` | Groq models used for image reading |
| `TAVILY_API_KEY`, `SEARXNG_URL` | empty | Optional search engines (keyless DuckDuckGo otherwise) |
| `AGENT_MAX_STEPS` | `30` | Upper limit on agent steps per task |
| `APP_ACCESS_KEY` | empty | Require a key for the UI and API |
| `MAX_BROWSER_SESSIONS` | `4` | Concurrent isolated browser contexts |

## Project structure

```
backend/
  app/
    main.py        FastAPI routes + WebSocket bridge (human-in-the-loop)
    agent.py       Agent loop, system prompt, tool execution
    browser.py     Playwright sessions, page snapshots, form actions
    llm.py         OpenAI-compatible client: model/provider failover, backoff, health checks
    captcha.py     Arithmetic parser (exact) + multi-pass OCR voting
    ocr.py         PyMuPDF text layer + RapidOCR for scanned pages
    documents.py   Uploads, AI field extraction, document Q&A
    search.py      DuckDuckGo / SearXNG / Tavily
    safety.py      SSRF guard, submit detection
    demo.py        Practice form with real CAPTCHAs
  tests/
frontend/
  src/
    hooks/useAgent.ts        WebSocket → chat state
    components/              Chat, step timeline, live browser, data tables
Dockerfile
```

## Why these choices

- **Gemini primary, Groq backup, both through OpenAI-compatible endpoints:** one small client and no vendor SDKs. Gemini's free tier has far higher per-minute token limits, which matters because one agent step is about 3–5K tokens. Groq is very fast but capped at 8K tokens per minute per model on the free tier.
- **RapidOCR (PP-OCR on ONNX Runtime):** the strongest free OCR that runs well on a CPU. Apache-2.0, around 15 MB of models, no GPU. (For GPU hosts, VLM OCR such as olmOCR or Surya would be a drop-in upgrade.)
- **Numbered element snapshots instead of screenshots-only:** cheaper prompts, precise actions and better results on free-tier token limits. Screenshots are still captured for the UI and for image CAPTCHAs.

## Responsible use

Automate only websites you own or are permitted to automate, and respect their terms of service. CAPTCHA solving is included for accessibility and testing on permitted sites, such as the built-in practice form.
