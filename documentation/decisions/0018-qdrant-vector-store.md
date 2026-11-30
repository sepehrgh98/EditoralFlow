---
title: ADR 0018 - Qdrant vector store
summary: Paper embeddings are stored in Qdrant, run as a Docker service for the app and in local (in-process) mode for tests and CI. Confirms the Phase 3 vector store choice left open in ADR 0002.
status: accepted
updated: 2026-11-29
---

# ADR 0018: Qdrant vector store

- **Status:** Accepted
- **Date:** 2026-11-29

## Context

Phase 3 adds meaning search over 5,183 SciFact papers. ADR 0002 named Qdrant but left the choice (Qdrant vs. pgvector) to the Phase 3 design. At this size, vectors also fit in memory.

## Options considered

1. **Qdrant: Docker service for the app, local mode for tests and CI.** **(chosen)**
2. Plain in-memory vectors with NumPy.
3. pgvector in Postgres.

## Decision

Use Qdrant. The app talks to a Qdrant service in `backend/docker-compose.yml` with a data volume. Tests and CI use the same client in local mode, with no server. Collections are named after the embedding model so vectors from different models never mix. If the collection is missing, the backend fails at startup with a message to run `make embed`.

## Consequences

- Realistic setup that carries over to deployment (Phase 7).
- One more service in Docker Compose, and a one-time `make embed` step.
- CI needs no extra service.
