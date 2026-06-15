# Sales Automation Agents

**Production-ready agentic AI system for B2B sales automation.**
Automates LinkedIn lead research → ICP scoring → personalised email + DM outreach → reply engagement — end-to-end, with human-in-the-loop approval for every LinkedIn DM.

Built as a freelancer service template: deploy for a client in a day, charge $3K–$20K per engagement.

---

## What It Does

A prospect that used to take a sales rep 45 minutes to research, score, and write outreach for takes this system under 2 seconds — with no API cost in dev mode and zero risk of LinkedIn account bans.

```
You describe your ideal customer  →  system finds them on LinkedIn
                                  →  scores each lead 0–100 against your ICP
                                  →  writes a personalised cold email (saved as Gmail draft)
                                  →  writes a LinkedIn DM (queued for your approval)
                                  →  monitors replies and engagement
```

Everything streams live to your browser via Server-Sent Events. Every LinkedIn DM waits in an approval queue — nothing auto-sends.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         CLIENT                                      │
│   Browser / curl / any HTTP client                                  │
└────────────────────┬────────────────────────────────────────────────┘
                     │  REST + Server-Sent Events (SSE)
                     ▼
┌─────────────────────────────────────────────────────────────────────┐
│                     FastAPI  (api/)                                 │
│                                                                     │
│  POST /leads/research    →  202 Accepted  +  run_id                 │
│  GET  /leads/runs/{id}   →  live status (queued/running/complete)   │
│  GET  /stream/runs/{id}  →  SSE event stream (node-by-node updates) │
│  GET  /leads             →  scored + outreach-ready leads           │
│  GET  /linkedin-queue    →  DMs awaiting human approval             │
│  POST /campaigns         →  multi-campaign orchestration            │
└────────────────────┬────────────────────────────────────────────────┘
                     │  BackgroundTask (non-blocking)
                     ▼
┌─────────────────────────────────────────────────────────────────────┐
│               LangGraph Agent Pipeline  (agents/)                   │
│                                                                     │
│   START                                                             │
│     │                                                               │
│     ▼                                                               │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  Researcher Node                                             │   │
│  │  Finds LinkedIn profiles matching ICP (title, industry, geo) │   │
│  │  Dev mode:  rich stub leads  (free, zero API cost)           │   │
│  │  MCP mode:  → linkedin_server → Proxycurl API  (ToS-safe)    │   │
│  │  Direct:    → Proxycurl REST via httpx                        │   │
│  └──────────────────────┬───────────────────────────────────────┘   │
│                         │  raw_leads[]                              │
│                         ▼                                           │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  Scorer Node                                                 │   │
│  │  Scores each lead 0–100 against ICP criteria                 │   │
│  │  Dev mode:  rule-based keyword scoring  (free)               │   │
│  │  Prod mode: GPT-4o-mini  (nuanced, considers signals)        │   │
│  │  Filters out leads < 60. Sorts by score desc.                │   │
│  └──────────────────────┬───────────────────────────────────────┘   │
│                         │  scored_leads[]                           │
│                         ▼                                           │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  Outreach Node                                               │   │
│  │  For each qualified lead:                                    │   │
│  │  1. Checks ProspectMemory → skip if already contacted        │   │
│  │  2. Writes personalised cold email (subject + body)          │   │
│  │  3. Saves email as Gmail draft (human reviews before send)   │   │
│  │  4. Writes LinkedIn DM (max 300 chars)                       │   │
│  │  5. Queues DM as pending_approval  ← NEVER auto-sends        │   │
│  │  Dev mode:  template copy  (free)                            │   │
│  │  Prod mode: GPT-4o email + GPT-4o-mini DM                   │   │
│  └──────────────────────┬───────────────────────────────────────┘   │
│                         │  outreach_leads[], dm_queue[]             │
│                         ▼                                           │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  Engagement Node                                             │   │
│  │  Monitors Gmail threads for replies                          │   │
│  │  Logs engagement events (opened, replied, bounced)           │   │
│  │  Updates lead status in CRM                                  │   │
│  └──────────────────────┬───────────────────────────────────────┘   │
│                         │                                           │
│                        END                                          │
└─────────────────────────────────────────────────────────────────────┘
                     │
          ┌──────────┼──────────┐
          ▼          ▼          ▼
┌──────────────┐ ┌────────┐ ┌──────────────────────┐
│ MCP Servers  │ │ChromaDB│ │  SQLite Checkpoints   │
│              │ │        │ │                       │
│ linkedin_    │ │Prospect│ │ AsyncSqliteSaver       │
│ server       │ │Memory  │ │ Resume interrupted    │
│ (Proxycurl)  │ │        │ │ runs. Inspect state   │
│              │ │Know-   │ │ at any checkpoint.    │
│ crm_server   │ │ledge   │ │                       │
│ (HubSpot)    │ │Base    │ │                       │
│              │ │(RAG)   │ │                       │
│ email_server │ │        │ │                       │
│ (Gmail)      │ │        │ │                       │
└──────────────┘ └────────┘ └──────────────────────┘
```

### Key Design Decisions

**MCP via stdio, not TCP.** LinkedIn, CRM, and Gmail servers run as subprocess stdio transports. No extra Docker containers, no network ports, no auth overhead. Swap Proxycurl for Apollo.io by updating one MCP server — agent code untouched.

**Single worker, in-process state.** Run registry and leads DB live in process memory. `--workers 1` is intentional. Scale horizontally (multiple containers + Redis) rather than vertically.

**SSE replay from cursor.** The run event log is an append-only list. SSE clients start at cursor=0 and replay everything — late connections miss nothing. Multiple clients can subscribe to the same run simultaneously.

**Human-in-the-loop DMs.** Every LinkedIn DM is written by the agent and sits at `pending_approval`. You review, edit, and approve from `/linkedin-queue`. The agent never clicks "Send" on LinkedIn. This is non-negotiable.

**Dev mode with zero cost.** No API keys = stub LinkedIn data + rule-based scoring + template copy. The full 4-node pipeline runs, SSE streams, leads populate. You can demo the entire system to a client before spending a dollar.

---

## Multi-Agent Supervisor (Parallel Campaigns)

For running multiple ICP campaigns simultaneously:

```
SupervisorAgent
      │
      │  LangGraph Send API (parallel fan-out)
      ├──────────────────────┬──────────────────────┐
      ▼                      ▼                      ▼
Campaign A             Campaign B             Campaign C
(SaaS VP Sales)   (Fintech CRO)        (Enterprise IT)
      │                      │                      │
      └──────────────────────┴──────────────────────┘
                             │
                    aggregate_results
                             │
                            END
```

Campaigns run in parallel. `operator.add` reducers on annotated list fields make parallel state writes safe.

---

## Stack

| Layer | Technology | License |
|---|---|---|
| API framework | FastAPI 0.137 + Uvicorn 0.49 | MIT — Free |
| SSE streaming | sse-starlette 3.4 | BSD — Free |
| Agent orchestration | LangGraph 1.2.5 | MIT — Free |
| LLM chains | LangChain 1.3.9 | MIT — Free |
| Tool protocol | MCP 1.27 (stdio transport) | MIT — Free |
| Checkpointing | AsyncSqliteSaver + aiosqlite | MIT — Free |
| Vector store | ChromaDB 1.5.9 | Apache 2.0 — Free |
| Data validation | Pydantic 2.13 | MIT — Free |
| Logging | structlog 26.1 | MIT — Free |
| Containerisation | Docker + Compose | Apache 2.0 — Free |
| LinkedIn data | Proxycurl API | Paid — **Optional** |
| LLM scoring/copy | OpenAI GPT-4o/4o-mini | Paid — **Optional** |
| Gmail send | Google Gmail API | Free (OAuth) |

**Total infrastructure cost in dev mode: $0.**

---

## Project Structure

```
sales-automation-agents/
├── api/
│   ├── main.py                  # FastAPI app, load_dotenv, CORS, lifespan
│   ├── routes/
│   │   ├── leads.py             # POST /research, GET /leads, GET /runs
│   │   ├── stream.py            # GET /stream/runs/{id}, /stream/demo
│   │   ├── campaigns.py         # Campaign CRUD
│   │   └── linkedin_queue.py    # DM approval queue
│   ├── core/
│   │   └── run_registry.py      # Shared run state (append-only events)
│   └── models/
│       └── schemas.py           # Pydantic models: Lead, ICP, Campaign
├── agents/
│   ├── graph.py                 # StateGraph: build_graph(checkpointer=None)
│   ├── state.py                 # AgentState TypedDict + DMQueueItem
│   ├── researcher.py            # Dev/MCP/Direct mode lead research
│   ├── scorer.py                # Rule-based (dev) / GPT-4o-mini (prod)
│   ├── outreach.py              # Template (dev) / GPT-4o (prod) copy
│   ├── engagement.py            # Gmail reply monitoring
│   ├── checkpoint.py            # AsyncSqliteSaver context manager
│   └── supervisor.py            # Supervisor + Send API parallel fan-out
├── mcp_servers/
│   ├── linkedin_server.py       # Proxycurl search + enrich (dev stubs built-in)
│   ├── crm_server.py            # CRM upsert, log activity, pipeline summary
│   └── email_server.py          # Gmail draft create + thread monitor
├── memory/
│   ├── vector_store.py          # ProspectMemory + KnowledgeBase (ChromaDB)
│   └── embeddings.py            # Embedding utilities
├── tests/
│   ├── conftest.py              # autouse fixtures: no checkpoints, clean registry
│   ├── test_agents.py           # 23 tests — all 4 agent nodes + graph structure
│   ├── test_api.py              # API route tests
│   ├── test_mcp_servers.py      # MCP tool call tests
│   ├── test_phase4.py           # 14 tests — supervisor, checkpoints, astream
│   ├── test_phase5.py           # 25 tests — run registry, SSE, real graph run
│   └── test_phase6.py           # 37 tests — Docker config validation
├── Dockerfile                   # Multi-stage, non-root, healthcheck
├── docker-compose.yml           # api + chromadb, named volumes
├── .env.example                 # All secrets documented, none committed
├── .dockerignore                # Keeps image lean and secret-free
├── Makefile                     # build / up / down / logs / test / shell
└── requirements.txt             # Pinned versions (pip freeze)
```

---

## Quickstart

### Dev mode (zero cost, no API keys needed)

```bash
git clone https://github.com/aiml-biswa93/sales-automation-agents
cd sales-automation-agents
cp .env.example .env          # no keys required for dev mode

# Option A — Docker (recommended)
make up
# or: docker compose up --build

# Option B — local Python
pip install -r requirements.txt
make dev
# or: uvicorn api.main:app --reload
```

Then open `http://localhost:8000/docs` — interactive Swagger UI.

### Run your first research campaign

```bash
# Start a lead research run
curl -X POST http://localhost:8000/leads/research \
  -H "Content-Type: application/json" \
  -d '{
    "icp": {
      "industry": "SaaS",
      "job_titles": ["VP Sales", "CRO"],
      "company_size_min": 10,
      "company_size_max": 500
    },
    "max_leads": 5
  }'
# → {"run_id": "...", "status": "queued"}

# Stream live agent updates
curl -N http://localhost:8000/stream/runs/{run_id}

# Get scored + outreach-ready leads
curl http://localhost:8000/leads

# Review LinkedIn DMs before they go anywhere
curl http://localhost:8000/linkedin-queue
```

### Enable live data (production mode)

Add to `.env`:
```bash
OPENAI_API_KEY=sk-...          # GPT-4o scoring + personalised copy
PROXYCURL_API_KEY=...          # Real LinkedIn search + enrichment
```

Restart — same code, same endpoints, now backed by real data and LLM-written copy.

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Health check |
| GET | `/` | Service info |
| POST | `/leads/research` | Start a research run (202 + run_id) |
| GET | `/leads/runs/{id}` | Poll run status |
| GET | `/leads` | List scored leads (filterable by status, score) |
| GET | `/leads/{id}` | Fetch a single lead |
| GET | `/stream/runs/{id}` | SSE: live events from a run |
| GET | `/stream/demo` | SSE: quick demo run (no POST needed) |
| GET | `/campaigns` | List campaigns |
| POST | `/campaigns` | Create campaign |
| GET | `/linkedin-queue` | DMs awaiting your approval |
| POST | `/linkedin-queue/{id}/approve` | Approve a DM for sending |
| GET | `/linkedin-queue/stats` | Queue summary |

Full interactive docs: `http://localhost:8000/docs`

---

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | — | GPT-4o scoring + copy. Without it: rule-based dev mode |
| `PROXYCURL_API_KEY` | — | LinkedIn search + enrich. Without it: stub leads |
| `USE_MCP_RESEARCHER` | `false` | Route researcher through MCP server (recommended for prod) |
| `CHECKPOINT_ENABLED` | `true` | Persist graph state to SQLite (set false in tests) |
| `CHECKPOINT_DB_PATH` | `checkpoints.db` | SQLite path (use `/app/data/` in Docker) |
| `GMAIL_TOKEN_PATH` | `token.json` | OAuth token for Gmail drafts |
| `CHROMADB_HOST` | `chromadb` | ChromaDB hostname (service name in docker-compose) |
| `LOG_LEVEL` | `info` | debug / info / warning / error |

---

## Test Suite

```bash
make test           # all 134 tests
make test-phase3    # 23 tests — agent nodes
make test-phase4    # 14 tests — supervisor + parallel campaigns
make test-phase5    # 25 tests — FastAPI + LangGraph integration
make test-phase6    # 37 tests — Docker config validation
make test-cov       # coverage report
```

134 tests, 0 failures. No Docker daemon required. No API keys required.

---

## Benefits

### For B2B Sales Teams

**Time saved per prospect:** A typical SDR spends 45–60 minutes researching a prospect, writing personalised outreach, and logging to CRM. This system does the same work in under 2 seconds.

**Consistency at scale:** Human reps have good days and bad days. The agent applies your exact ICP criteria and your best email structure every single time, to every lead.

**No LinkedIn ban risk:** All LinkedIn data goes through Proxycurl's compliant API — no browser automation, no scraping. Your account is never touched.

**Human stays in control:** The system writes the DM. You read it, edit if needed, approve it. Nothing reaches a prospect without your sign-off. This is architecturally enforced — the DM queue has no "auto-approve" button.

**Pluggable data sources:** Proxycurl, Apollo.io, PhantomBuster — swap the MCP server, keep every line of agent code. The agent calls `search_people` regardless of what's behind it.

### For Freelancers Deploying This

**Fast deployment:** Copy `.env.example`, fill in API keys, `docker compose up`. The system is live in under 5 minutes. No ML expertise required on the client side.

**Low operating cost:** Infrastructure is 100% open source. The only recurring costs are Proxycurl credits (pay-per-call) and OpenAI tokens (~$0.01–0.05 per lead researched, scored, and copy written). At 100 leads/day: under $5/day.

**No vendor lock-in:** FastAPI, LangGraph, ChromaDB, SQLite — all MIT/Apache licensed. The client owns the code. You can host it anywhere: their own server, AWS, GCP, Railway, Fly.io.

**Extensible:** Adding a new data source = write one MCP server. Adding a new agent step (e.g. Twitter/X monitoring, intent data from Bombora) = add one LangGraph node. The pattern is consistent throughout.

---

## ROI

### Time ROI (per SDR, per month)

| Task | Manual time | Automated time | Saved |
|---|---|---|---|
| LinkedIn research (100 leads) | 75 hrs | 0.05 hrs | **74.95 hrs** |
| ICP scoring + filtering | 10 hrs | 0 hrs | **10 hrs** |
| Writing cold emails | 20 hrs | 0 hrs | **20 hrs** |
| Writing LinkedIn DMs | 10 hrs | 0.1 hrs (approval) | **9.9 hrs** |
| CRM data entry | 8 hrs | 0 hrs | **8 hrs** |
| **Total** | **123 hrs** | **0.15 hrs** | **122.85 hrs** |

At a fully-loaded SDR cost of $40/hr (salary + benefits + tools): **$4,914 saved per SDR per month.**

One SDR working this system can cover the volume that previously required 3–4 reps doing manual prospecting.

### Revenue ROI

Reply rates from generic outreach average 1–3%. Personalised outreach (name, company, specific pain point) consistently achieves 8–15%.

| Metric | Manual outreach | AI-personalised outreach |
|---|---|---|
| Leads researched per day | 8 | 500+ |
| Reply rate | 2% | 10–12% |
| Replies per day | 0.16 | 50–60 |
| Meetings booked (30% of replies) | 0.05/day | 15–18/day |
| Revenue per meeting ($5K ACV) | $250/day | **$75,000–90,000/day** |

These are directional numbers — actual results depend on ICP quality, copy, and offer. The system amplifies whatever is already working; it does not fix a broken offer.

### Cost to Deploy

| Item | Monthly cost |
|---|---|
| Proxycurl API (500 leads/day) | ~$150 |
| OpenAI API (~$0.03/lead) | ~$450 |
| Server (1 vCPU, 2 GB RAM) | ~$20 |
| ChromaDB (self-hosted) | $0 |
| All other infrastructure | $0 |
| **Total** | **~$620/month** |

**Payback period:** Under 1 booked meeting at a $5K ACV deal covers 8× the monthly operating cost.

### Freelancer Pricing Benchmarks

| Engagement type | Price range | Typical timeline |
|---|---|---|
| Setup + deployment (single client) | $3,000 – $5,000 | 1–3 days |
| Custom ICP + copy tuning | $2,000 – $4,000 | 2–5 days |
| Full integration (CRM + Gmail) | $5,000 – $8,000 | 1 week |
| Ongoing retainer (monitoring + tuning) | $1,500 – $3,000/mo | Recurring |
| Enterprise multi-team deployment | $15,000 – $25,000 | 2–4 weeks |

---

## Roadmap

- [ ] Web UI — React dashboard for run management and DM approval
- [ ] CRM sync — HubSpot + Salesforce write-back via MCP
- [ ] Intent data — Bombora / G2 buyer intent signals fed into scorer
- [ ] A/B testing — compare copy variants, track which subject lines convert
- [ ] Multi-channel — Twitter/X DMs, WhatsApp Business API
- [ ] Webhook support — trigger runs from CRM events (new deal stage, inbound form)
- [ ] Redis-backed registry — enable multi-worker horizontal scaling

---

## Security

- Secrets are never baked into Docker images. Every key is injected at runtime via `.env`.
- `.env` is in `.gitignore`. `.dockerignore` excludes it from builds.
- MCP servers run as subprocess stdio — no network ports exposed for internal tools.
- LinkedIn DMs require explicit human approval. The queue has no auto-send path.
- The container runs as a non-root user (`appuser`).

---

## License

MIT — use freely, deploy for clients, build products on top.
