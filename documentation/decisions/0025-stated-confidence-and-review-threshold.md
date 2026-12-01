---
title: ADR 0025 - Stated confidence and review threshold
summary: The verifier states a 0-1 confidence; calibration is measured, and the review threshold is chosen from the accuracy vs. coverage curve. Self-consistency sampling is a fallback.
status: accepted
updated: 2026-11-30
---

# ADR 0025: Stated confidence and review threshold

- **Status:** Accepted
- **Date:** 2026-11-30

## Context

Phase 4 must decide which claims to answer and which to flag for review, and show the trade-off between accuracy and abstention.

## Options considered

1. **Verifier states its confidence; calibration is measured.** **(chosen)**
2. Self-consistency: ask several times and use agreement (about 3x cost).
3. Retrieval scores only.

## Decision

The verifier's structured answer includes `confidence` (0-1). The eval reports calibration and an accuracy vs. coverage curve from stored confidences. `CONFIDENCE_THRESHOLD` is chosen from that curve and recorded with its reason; below it a verdict becomes "not enough info" with `needs_review=true`. If stated confidence proves badly calibrated, self-consistency is tested on a small sample.

## Consequences

- No extra model calls to get the curve.
- Stated confidence can be overconfident; calibration makes that visible.
- Phase 5 routes `needs_review` claims to the editor.
