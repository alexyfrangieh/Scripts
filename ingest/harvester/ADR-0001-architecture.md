# ADR-0001: Harvester Query Interface Architecture

**Date:** 2024-10-12  
**Status:** Accepted  
**Decision Maker:** Codex agent (acting as lead engineer)  

## Context

The Harvester initiative requires a query-centric experience for analysts evaluating 30MTA metadata. Requirements include:

- High-throughput PostgreSQL access with safe abstractions.
- External tool support (Excel, Tableau, notebooks) via REST endpoints.
- UI that can evolve while remaining decoupled from API logic.
- Visual layout: **compact header query toolbar**, **context side pane**, **tabbed main stage** for results and analysis.

## Decision

1. **Backend Framework:** use **FastAPI** as the primary application layer.  
   - Hosts REST endpoints for external consumers.  
   - Provides dependency injection for database pool access.  
   - Exposes OpenAPI docs to facilitate cross-team integration.

2. **Database Layer:** adopt the previously created `harvester.db.Database` wrapper built on **psycopg 3 AsyncConnectionPool**.  
   - Ensures parameterised queries.  
   - Supports future expansion as new 30MTA processors arrive.  
   - Centralises connection configuration via environment variables.

3. **UI Shell:** serve a **static HTML + vanilla JS experience** alongside the FastAPI app.  
   - The UI delivers a single cached page with an always-on query toolbar, tabbed content (“Query”, “Results”, “Analysis”, “Custom”), and lightweight data binding.  
   - Because the UI is framework-agnostic, dropping in React / Reflex later only requires consuming the existing REST endpoints.

4. **Project Structure:** create a modular package under `Scripts/ingest/harvester/`:

```
harvester/
├── api/               # FastAPI routers & schemas
├── ui/                # Legacy experiments (kept for future framework swaps)
├── services/          # Business logic, query builder
├── db.py              # Async pool (existing)
├── settings.py        # Configuration
├── main.py            # FastAPI app entry point
├── static/            # Vanilla JS UI (assets, timeline plotting)
└── ADR-XXXX-*.md      # Architecture notes
```

5. **Deployment:** run as a standalone ASGI app (e.g., `uvicorn harvester.main:app --reload`). Systemd/Nginx configs will be provided later.

## Rationale

- FastAPI balances performance with clarity, and integrates nicely with streaming responses requested by stakeholders.
- Using psycopg’s async pool avoids the connection bottleneck that previously blocked Day 3.
- A static asset bundle keeps first render fast, avoids dual runtimes, and still leaves the door open to migrate to a heavier framework if needed.
- The modular structure isolates concerns (API, services, UI), making the codebase scalable as additional 30MTA feeds appear.

## Consequences

- UI assets are aggressively cached; deployments must bump cache-busting query strings when releasing new builds.  
- Teams must install psycopg 3 extras (`pip install psycopg[binary,pool]`).  
- Future ADRs will capture specific query builder implementations and UI component design.

## Follow-up Tasks

- Scaffold FastAPI app with placeholder routes (`/api/v1/projects`, `/api/v1/projects/{id}/images`).  
- Document the static asset build/release process (cache-busting, version pinning).  
- Add integration tests to verify the database pool lifecycle and query abstractions.
