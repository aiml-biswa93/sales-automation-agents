# 🚀 Sales Automation Agents

An agentic AI system for automating B2B sales workflows — lead research, scoring, personalised outreach, and CRM sync — built as a freelancer service template.

## Stack
| Layer | Technology |
|---|---|
| API | FastAPI + Uvicorn (async, SSE streaming) |
| Agent Orchestration | LangGraph + LangChain |
| Tool Integration | Model Context Protocol (MCP) |
| Memory / RAG | ChromaDB vector store |
| Containerisation | Docker + Docker Compose |

## Architecture

```
Client Request
     │
     ▼
FastAPI (api/)          ← REST + SSE streaming
     │
     ▼
LangGraph Graph (agents/)
  ├── ResearcherAgent   ← finds & scrapes leads
  ├── ScorerAgent       ← ranks leads by ICP fit
  └── OutreachAgent     ← writes personalised emails
     │
     ├── MCP Servers (mcp_servers/)
     │     ├── CRM Server   ← HubSpot / Salesforce
     │     └── Email Server ← Gmail / SMTP
     │
     └── VectorDB (memory/)
           └── ChromaDB     ← prospect memory + RAG
```

## Project Structure

```
sales-automation-agents/
├── api/                  # FastAPI application
│   ├── main.py           # App entrypoint
│   ├── routes/           # Endpoint modules
│   └── models/           # Pydantic schemas
├── agents/               # LangGraph agent graph
│   ├── graph.py          # Main orchestration graph
│   ├── state.py          # Shared agent state
│   ├── researcher.py     # Lead research agent
│   ├── scorer.py         # Lead scoring agent
│   └── outreach.py       # Outreach copy agent
├── mcp_servers/          # MCP server implementations
│   ├── crm_server.py     # CRM integration
│   └── email_server.py   # Email integration
├── memory/               # Vector store + RAG
│   ├── vector_store.py   # ChromaDB client
│   └── embeddings.py     # Embedding utilities
├── docker/               # Dockerfiles
├── tests/                # Test suite
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

## Quickstart

```bash
# 1. Clone & enter
git clone https://github.com/aiml-biswa93/sales-automation-agents
cd sales-automation-agents

# 2. Copy env and fill in your keys
cp .env.example .env

# 3. Run with Docker
docker-compose up --build

# 4. Hit the API
curl http://localhost:8000/docs
```

## Modules (Built Phase by Phase)

- **Phase 1** — FastAPI foundations: routes, streaming, webhooks
- **Phase 2** — MCP servers: CRM + Gmail connectors
- **Phase 3** — LangGraph agents: Researcher, Scorer, Outreach
- **Phase 4** — Multi-agent orchestration + shared state
- **Phase 5** — Integration: agents ↔ FastAPI ↔ MCP ↔ VectorDB
- **Phase 6** — Docker packaging + production deployment
