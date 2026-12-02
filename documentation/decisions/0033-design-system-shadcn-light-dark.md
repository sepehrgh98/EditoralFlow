---
title: ADR 0033 - Design system with shadcn/ui, light and dark themes
summary: The frontend uses shadcn/ui components on Radix and Tailwind 4, Inter plus Source Serif, lucide icons and semantic tokens for light and dark themes.
status: accepted
updated: 2026-12-01
---

# ADR 0033: Design system with shadcn/ui, light and dark themes

- **Status:** Accepted
- **Date:** 2026-12-01

## Context

The frontend is hand-styled Tailwind with native form controls and one dark theme. It looks like a demo. Phase 6.5 needs dialogs, tabs, menus, tooltips and toasts that are accessible and consistent, and the owner wants both light and dark themes.

## Options considered

1. **Keep hand-written components.** No dependencies, but every dialog, menu and focus trap must be built and tested by us.
2. **A full component library (MUI, Chakra, Mantine).** Fast, but heavy, with its own styling system next to Tailwind and a recognisable look.
3. **shadcn/ui.** Radix primitives for behaviour and accessibility, copied into the repo as source and styled with Tailwind.

## Decision

Option 3. Components live in `frontend/src/components/ui` and are ours to edit. Colours are CSS variables with a light and a dark set, switched by `next-themes` (System default). Verdicts get semantic tokens (`--verdict-supported`, `--verdict-contradicted`, `--verdict-review`, `--finding-style`, `--finding-grammar`). Inter for the interface and Source Serif 4 for article text, loaded with `next/font`. Icons from lucide-react.

## Consequences

- Accessible dialogs, menus and keyboard handling come from Radix.
- New dependencies: Radix packages, `class-variance-authority`, `clsx`, `tailwind-merge`, `lucide-react`, `next-themes`, `sonner`.
- Every colour must be a token so both themes stay correct; raw hex values in components are a review failure.
