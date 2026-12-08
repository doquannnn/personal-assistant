# Personal Assistant

A self-hosted AI assistant that runs **entirely on one consumer laptop**: a local 26B LLM, my own tool
servers for web research, Gmail, Calendar and Google Tasks, long-term memory, and a Flutter app I use
every day on my iPhone. No cloud LLM API. Conversations, memories and model weights never leave the machine.

> Side project, built solo in ~3 weeks (Nov 2026): 78 merged PRs, ~7.7K lines of Dart, ~13.8K lines
> of Python, 350+ automated tests, and a benchmark for every major design decision.
> Docs inside the repo are in Vietnamese (my daily language); this page is the English overview.

## What it does

- **Chat from anywhere**: a Flutter PWA on iPhone (also web/Android/desktop from the same code), plus Telegram.
  Replies stream in live, with the model's reasoning and every tool call shown under each answer.
- **Researches the web** in multiple rounds (search → read → extract verified facts → search again) and
  answers with cited sources and tables; also builds a de-duplicated daily news digest from several outlets.
- **Manages Gmail, Google Calendar and Google Tasks** in natural Vietnamese ("move tomorrow's meeting
  to 9am", "import my Apple Reminders export"), with a confirmation code required before mailing anyone else.
- **Remembers the user** across conversations (facts extracted in the background into a vector store),
  with a Memories screen to browse, delete, restore, and approve suggested clean-ups. Nothing changes
  without the user's approval.
- **Sees photos** (local vision model) and recalls past conversations by full-text search.

## Architecture

```
 iPhone PWA · browser · Telegram
        │  HTTPS + SSE, bearer token
        ▼
 ngrok ──▶ Caddy ── static Flutter web build (pre-compressed br/gz)
             │ /api/*
             ▼
        Hermes Agent ──────────┬──────────────────────┬─────────────┐
             │                 ▼                      ▼             ▼
             │        MCP tool servers (Python)    Qdrant        embedding server
             │        research · gmail/calendar    (memory)      (bge-m3)
             │        · google tasks
             ▼
        llm-proxy (my code: thinking budget, local time, background-job queue, metrics)
             ▼
        llama.cpp server: Gemma 4 26B-A4B (Q4) on the AMD iGPU via Vulkan, 64K context
```

Everything runs as Docker Compose services on one Linux laptop (Ryzen 7 8845HS, Radeon 780M iGPU,
28 GB shared RAM). Caddy behind ngrok is the **only** entry from the Internet; every other service
listens internally only. Details: [ARCHITECTURE.md](ARCHITECTURE.md), operations: [infra/README.md](infra/README.md).

**Key design choice: a thin client.** All AI logic lives in the agent; the app only renders. New
capabilities are added as MCP servers instead of patching the agent framework, and every tool's cost is
measured in prompt tokens before it ships.

## Engineering highlights

**Measured, not guessed.** Each significant change came with a benchmark that drives the real stack
the same way the app does ([bench/](bench/)):

| Problem | What I changed | Result |
|---|---|---|
| Web research answered from stale model knowledge | Own MCP research server (multi-round loop, Brave + SearXNG fallback, fact checking) | 4/15 → **12/15** questions correct, fact coverage 0.60 → 0.88 |
| Model "created" subtasks it never created | Redesigned the tool API (nested `subtasks`, ordered batches) | Apple Reminders import (65 items) **0/8 → 8/8** subtasks, 65/65 in the right list, 673 s → 199 s |
| Agent never searched past chats unless told "the other day…" | Load the tool eagerly + one targeted prompt rule | 31/57 → **43–47/57** recall questions |
| Every chat turn paid for a long prompt prefix | Trimmed tools/prompt, merged 3 MCP processes into one, prompt-cache warmup | prefix 11.2K → **8.9K tokens** per turn |
| Should rules move into on-demand "skills"? | A/B benchmark, 8 scenarios × 3 runs | Rejected: the model called `skill_view` **0/27** times and prompts got longer |
| Which local model? | llama.cpp throughput benchmarks on the iGPU | Gemma 4 26B-A4B: ~555 t/s prefill, ~26 t/s generation |

**Automated QA with a simulated user ("simlife").** Every night a Claude agent uses the assistant like
a real person for ~3 hours (reminders, calendar, mail), then re-reads the transcripts and files bugs with
quotes into a bug log; a report reaches Telegram at 7:30. It runs against my **real** Google account
through a deny-by-default guard proxy: it can only read/write items tagged `[SIM]` and only email my
own inbox. It has surfaced 28+ bugs so far (relative dates, all-day events, mistyped list names…), each
fixed in its own PR. See [bench/simlife/](bench/simlife/).

**Reliability for a single-box system.**
- Self-healing: crashed services restart, interrupted replies are recovered from the server, and the
  app never shows a silent failed turn.
- A watchdog service collects Dart crash reports, probes the public URL every 15 min, and sends a
  24-hour health digest (failures, speed) to Telegram.
- GPU-memory guard so the desktop session never crashes while the model is loaded; nightly backups.

**Security.** Single ingress, bearer-token API, secrets outside the repo, the agent may only email
third parties after the user types a one-time code (found and fixed in a self-run security review).

**Delivery.** Trunk-based: short branch → PR → squash-merge → a systemd timer rebuilds and deploys the
web app automatically. Tool versions are pinned in [versions.env](versions.env); a local, version-exact
documentation index ([docs-index/](docs-index/)) is rebuilt when a version changes, so code is written
against the docs of the version actually deployed. `./check` runs analyze + all tests before every commit.

## Tech stack

| Layer | Technology |
|---|---|
| Client | Flutter 3.47 / Dart 3.13 (PWA on iOS Safari; SSE streaming, Markdown, image upload) |
| Agent | Hermes Agent (tool calling, sessions in SQLite FTS5, Telegram gateway) |
| Model serving | llama.cpp (Vulkan), Gemma 4 26B-A4B QAT Q4, bge-m3 embeddings |
| Tools | Python MCP servers (uv workspace): web research, Gmail, Calendar, Google Tasks |
| Memory | mem0 + Qdrant, plus my own review/cleanup service (`memkeep`) |
| Infra | Docker Compose, Caddy, ngrok, systemd timers (deploy, backup, heal) |
| QA | `flutter test`, Python `unittest`, end-to-end benchmark suites, nightly simulated user |

## Repository layout

```
app/          Flutter client (data layer for the agent API; chat, conversations, memory screens)
agent/        Agent persona and tool rules (SOUL.md), example agent config
mcp_servers/  research/ (web research, news), google/ (Gmail, Calendar, Tasks)
infra/        Caddyfile, Dockerfiles, llm-proxy, watchdog, memkeep, deploy/backup/heal scripts
bench/        Benchmark suites and results (RESULTS*.md), simlife (simulated user)
docs/         Design plans and decision history
docs-index/   Builder for the version-pinned documentation index
```

## Running it

Requires Linux with Docker, a GPU that llama.cpp can use (Vulkan), and ~20 GB free RAM/VRAM for the model.

```bash
./start.sh   # builds and starts the whole stack; Ctrl+C stops everything
./check      # analyze + tests (Flutter app, infra, MCP servers)
```

First-time setup (model download, secrets, Google sign-in, ngrok) is in [infra/README.md](infra/README.md).

## How I built it

I worked with an AI coding agent (Claude Code) as a pair programmer, and set the project up so that
its output is checkable: project rules in [CLAUDE.md](CLAUDE.md), version-exact docs to read instead
of guessing APIs, mandatory analyze/tests before each commit, and benchmarks to decide whether a change
actually helped. I own the architecture, the trade-offs and the measurements; several ideas that looked
good (Hermes skills, a cheaper search backend, a different model) were dropped because the numbers said so.
