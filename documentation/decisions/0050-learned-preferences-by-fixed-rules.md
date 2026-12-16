---
title: ADR 0050 - Learn preferences with fixed rules, not a model
summary: A habit needs 3 dismissals across 2 reviews at an 80% rate, fades over time, and can only regroup style and grammar findings.
status: accepted
updated: 2026-12-15
---

# ADR 0050: Learn preferences with fixed rules, not a model

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

The app needs to decide when repeated dismissals are a habit. Editors must be able to see why something was learned, and a wrong guess could move a real error out of the main list.

## Options considered

1. Fixed thresholds with decay. **(chosen)**
2. Ask a model to summarise the editor's preferences.
3. Train a classifier on dismissals.

## Decision

A habit is one category in one place: a house rule, or a grammar category that code derives, in headlines, quotes or body text. It is active when:

- it has at least 3 dismissals across at least 2 reviews;
- at least 80% of its signals are dismissals, weighted with a 60-day half-life and rounded to a whole percent;
- its dismissals weigh at least 1.5 in total.

The last rule makes habits fade. The rate alone does not change with time, because all weights shrink together.

Keeps and restores count against a habit. An undone dismissal counts as nothing. The same words in one review count once, with the latest choice. Spelling findings, and findings code cannot classify, are never learned.

Habits turn on automatically. They may only regroup style and grammar findings. Claims are never affected.

## Consequences

- The same clicks always give the same result, and each habit can show its evidence.
- The memory eval runs the same rules without model calls.
- A real error that matches a habit will be grouped with the noise, so grouped findings must stay visible and restorable.
- A habit works by category and place. It cannot express finer preferences such as "only in sports stories".
- A grouped habit gets no new dismissals, so it fades in time and the editor sees those findings again. One new dismissal usually brings it back.

See [ADR 0036](0036-filter-citations-and-editorial-findings.md), [ADR 0049](0049-editor-only-memory-signals.md) and the [Phase 9 design](../phases/phase-9-editor-memory.md).
