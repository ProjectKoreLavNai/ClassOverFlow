---
name: implementation-brief
description: Produce a compact, evidence-based engineering debrief at the end of substantive coding work so a competent developer can understand, explain, and learn from what the agent did without asking follow-up questions. Use before the final response after meaningful code, architecture, state, API, data-flow, configuration, test, or behavior changes, and after substantial debugging or investigation when there is a concrete engineering lesson even if no code changed. Supplement the normal completion summary with learning-oriented rationale without repeating information it already covers. Skip or compress trivial edits, mechanical changes, and conversation-only work.
---

# Implementation Brief

Turn completed engineering work into developer understanding with minimal token overhead. Explain the implementation that actually exists, emphasizing decisions that shaped it rather than narrating every action.

Write for a competent developer. Teach the local implementation, not programming fundamentals.

## Rules

1. **Explain decisions, not activity.** Prefer why a boundary, state owner, API shape, listener, parameter, abstraction, error path, cache rule, dependency, or test strategy has its current shape over a chronological edit list.
2. **Anchor rationale in evidence.** Use task requirements, resulting code, repository conventions, tests, observed behavior, or explicit constraints. Never invent motives or reconstruct hidden chain-of-thought.
3. **Be selective.** Surface only choices that materially affect behavior, correctness, maintainability, extensibility, performance, or future work.
4. **Supplement the normal closeout without repeating it.** Preserve the agent's useful completion summary. Add the brief as a compact learning layer focused only on rationale, mechanics, or takeaways not already conveyed. Do not restate the same facts merely to fill the brief.
5. **Stay compact.** Default to roughly 80-160 words. Use less for simple work and exceed about 220 words only for genuinely independent architectural decisions.
6. **Be concrete.** Name the relevant component, hook, route, state owner, event, query key, API, schema, or test. Avoid unsupported phrases such as "for maintainability."

## Closeout workflow

Before the final response:

1. Inspect the completed work and verification evidence.
2. Pick at most 1-3 decisions with the highest learning value.
3. For each, determine: **what changed, why it has this shape, how the important flow works, and what constraint/pattern made the choice meaningful.**
4. Drop facts that merely restate the diff or obvious syntax.
5. Produce the smallest useful brief.

Never expose private reasoning traces. Report concise engineering rationale supportable from the work.

## What deserves explanation

Prioritize details involving:

- state ownership or synchronization;
- component/module/service boundaries;
- effects, listeners, subscriptions, cleanup, concurrency, or lifecycle;
- APIs, parameters, schemas, types, defaults, or caller contracts;
- reuse of an existing mechanism instead of a parallel abstraction;
- validation, retries, fallbacks, errors, or meaningful edge cases;
- caching, invalidation, query identity, persistence, or data flow;
- dependency/platform choices with plausible alternatives;
- compatibility, performance, security, accessibility, or operational constraints;
- tests that encode an important behavioral contract;
- investigations that rule out plausible causes or reveal a reusable diagnostic technique.

Usually omit imports, renames, formatting, boilerplate, generated code, obvious syntax, and routine commands.

## Code-change closeout

Use **Implementation brief** when a heading helps. Adapt these elements; do not force all of them:

- **Changed** — one sentence describing the behavioral or structural result, not a file inventory.
- **Why this shape** — 1-3 compact points covering the important decisions and concrete rationale.
- **How it works** — a short interaction flow when useful, e.g. `filter -> URL params -> query key -> refetch`.
- **Verified** — concise test/check/reproduction evidence.
- **Worth knowing** — at most one codebase-specific takeaway that helps with the next related change.

For a trivial/mechanical change, use at most one informative sentence or skip a standalone brief.

## Investigation-only closeout

Use **Investigation brief** when substantial debugging produced a useful conclusion but no code changed. Distill rather than repeat the debugging transcript:

- state the conclusion or best-supported cause;
- explain the key mechanism/evidence;
- give one useful implication, ruled-out path, or next debugging boundary when relevant;
- distinguish confirmed facts from remaining uncertainty.

## Quality test

A useful brief should help the developer answer at least one question such as:

- Why is this state owned here?
- Why does this effect/listener need this lifecycle?
- Why does this API or parameter have this shape?
- What is the important data/control flow?
- What existing repository pattern was intentionally followed?
- What would become incorrect or harder with the plausible alternative?

If it cannot, it is probably only a diff summary; improve it or shorten it.

## Examples

### Code change

**Implementation brief**

**Changed:** Added URL-synchronized filtering to the transactions table.

**Why this shape:** The URL remains the source of truth instead of duplicating filter state locally, so refresh/back navigation preserve the view without synchronization code. The implementation also reuses the existing debounced search hook, preserving its cancellation behavior.

**How it works:** filter control -> search params -> route-derived query state -> query key change -> filtered refetch.

**Worth knowing:** Future shareable filters should extend the route schema rather than add component-only state.

### Investigation only

**Investigation brief**

The failure occurs before response parsing: the client builds the endpoint with an undefined account ID. Network handling and JSON decoding are downstream symptoms. It reproduces when navigation happens before account hydration completes, making initialization the next boundary to address. No code changed; the remaining design choice is whether routing should wait for hydration or the client should reject missing IDs explicitly.
