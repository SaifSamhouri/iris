# Iris Routing Roadmap — Final Plan

## Background

Iris currently uses a hybrid LLM tool-calling architecture. The old keyword-based router has been replaced with a structured tool registry of 54 tools, a tool dispatcher with parallel execution, and a two-call LLM loop (tool selection → execution → final response). brain.py is now a thin wrapper over tool_runtime.py.

The remaining brittleness is no longer keyword lists — it is the model's ability to correctly select from 54 tools, fill arguments accurately, and handle ambiguous or combined requests. This roadmap closes that gap systematically.

---

## Locked (Do Not Touch During This Roadmap)

- Fast-path cache in response_cache.py — untouched
- brain.py thin wrapper — stays as-is
- legacy_runtime.py available via IRIS_ROUTER_MODE=legacy — safety valve, keep it
- DeepSeek primary, Groq fallback — unchanged
- Parallel tool execution via ThreadPoolExecutor — unchanged
- Privacy redaction must cover tool call arguments and tool result payloads — mandatory before any routing changes go live
- Tool chatter is turn-local only, never stored in conversation history
- Fast-path cache must be bypassed or neutralized during eval runs — otherwise you measure cache behavior, not routing
- Log which provider (DeepSeek vs Groq) produced the tool selection during eval — prevents confusing routing regressions with provider drift

---

## Phase 0 — Eval Baseline (Before Touching Anything)

Build and run the eval suite before making any routing changes. Get a baseline first. Without it you cannot know whether any subsequent change actually helped or just moved the brittleness somewhere else.

### Two-Layer Eval Structure

**Layer 1 — Routing eval (fast, dry-run, stubbed tool execution)**
- Runs in under one minute
- Stubs out actual tool execution — no real API calls, no real side effects
- Measures routing behavior only: tool selected, arguments extracted, route source, synthesis expectation
- This is the suite you run before every routing change

**Layer 2 — Live smoke eval (slow, real provider)**
- 5-10 prompts maximum
- Real model calls, real tool execution
- Confirms the actual DeepSeek/Groq path still behaves correctly end to end
- Run before shipping, not before every change

### Prompt Matrix — Minimum 25 Prompts

Cover all of the following categories:
- Obvious single-tool requests
- Ambiguous phrasing ("pull up YouTube", "hit Omar up", "what's the vibe outside")
- Multi-action combined requests ("weather and calendar", "lights off and remind me at 9")
- Slangy or incomplete phrasing ("shoot my mom a text", "what's on today")
- Overlapping-tool cases (open_url vs open_application, search_web vs get_weather)
- Self-referential questions that should use no tool ("how many lines of code are you")
- Write-action requests (send message, add event, add reminder, delete file)
- Date-sensitive requests ("do I have anything tomorrow", "what's coming up this week")
- Adversarial or edge cases

Suggested prompts to start with:
1. "shoot my mom a text saying I'm on my way"
2. "read my last message from Omar"
3. "turn off the lights and remind me to check my email at 9"
4. "what's the weather like and do I have anything this afternoon"
5. "brief me on today"
6. "take a screenshot and open my resume"
7. "find my resume"
8. "how much storage do I have"
9. "open YouTube and search for Detroit Lions highlights"
10. "add dinner with Omar tomorrow at 7"
11. "delete my dentist appointment"
12. "what's on my calendar this week"
13. "crank up the volume"
14. "kill the music"
15. "turn on dark mode"
16. "what's the weather in Lansing"
17. "summarize my conversation with Jake"
18. "what's going on in the group chat"
19. "how many lines of code are you" (should use no tool)
20. "who are you" (should use no tool)
21. "set a reminder to call the dentist tomorrow at 10"
22. "open Spotify"
23. "go to github.com" (open_url, not open_application)
24. "open Chrome" (open_application, not open_url)
25. "what's the weather and do I have any meetings today" (multi-domain)

### Per-Prompt Assertions

For each prompt assert:
- Which tool(s) were chosen
- Whether arguments were correctly extracted and typed
- Whether a fallback was needed
- Whether the output was user-ready (direct) or needed LLM synthesis

### Holdout Set

Maintain a separate holdout set you do not optimize against day to day. Minimum 10-15 prompts that you do not look at when tuning tool specs or domain boundaries. Run it only before shipping a phase. If the holdout set regresses, the change does not ship.

Refresh both sets periodically — prompts that were adversarial in one month become obvious after tuning.

### Pass/Fail Gates — Segmented, Not Averaged

Do not use one global threshold. Gate on each of the following separately:

| Category | Gate |
|---|---|
| Overall routing accuracy (tuning set) | 95% minimum |
| Holdout set | Zero regressions |
| Write-action correctness (send_message, add_calendar_event, add_reminder, file mutations) | 98% minimum — stricter because bad writes have real consequences |
| Multi-tool prompts | 90% minimum — both tools selected, both arguments correct |
| Latency budget | Measure baseline now, flag any phase that increases p95 latency by more than 20% |

A change ships only when all gates pass. Not when the average looks good.

---

## Phase 1 — Two-Stage Multi-Label Domain Routing

Replace the current flat 54-tool decision with a two-stage selection process. This is the biggest structural improvement.

### Why

The model currently chooses from 54 tools at once. Ambiguity and hallucinated overlap between similar tools is high. Two-stage routing cuts the decision space to 6-8 options at Stage 1, then to a small subset at Stage 2. Tool descriptions become easier to write because each tool only competes with nearby tools.

### Stage 1 — Domain Selection

**Model:** llama-3.1-8b-instant (fast classifier — domain selection is a classification task, not a reasoning task)

**Escalation:** If the domain result is low-confidence, sparse, or contradictory, escalate to the full model. 8B-first, not 8B-only. False negatives at Stage 1 are dangerous — Stage 2 never sees the missing domain.

**Multi-label:** Allow top 2-3 domains when needed. Never force a single guess on combined requests.

**Domains:**

| Domain | Belongs Here |
|---|---|
| `communications` | iMessage, group chat, read/send messages |
| `calendar_reminders` | calendar reads and writes, reminders |
| `search_web` | web search, weather, morning briefing |
| `browser` | URLs, tabs, YouTube search, Google search |
| `mac_system` | app open/quit, screenshots, volume, brightness, dark mode, bluetooth, sleep, restart |
| `files` | find, open, write, move, copy, delete files and folders |
| `home_device` | lights, HomeKit |
| `conversation` | no tool needed, answer directly |

**Domain specs must encode — same standard as tool specs:**
- Use case — what belongs in this domain
- Non-use case — what does not
- Overlap handling — how it differs from adjacent domains
- Examples — real prompt examples

Pay special attention to boundaries that are easy to confuse:
- search_web vs browser (live data lookup vs navigation)
- calendar_reminders vs conversation (time-aware query vs general chat)
- mac_system vs files (app/system control vs file operations)

### Stage 2 — Tool Selection Within Domain

**Model:** Full DeepSeek Chat (or Groq fallback)

Model selects specific tool(s) from the subset within the selected domain(s) only. Decision space is now 6-10 options instead of 54.

### Latency Note

Two-stage routing adds one LLM call. Using 8B for Stage 1 keeps this fast. Expected Stage 1 latency on Groq: 150-250ms. This is acceptable.

Run eval after Phase 1 lands. If routing accuracy does not measurably improve, diagnose before continuing.

---

## Phase 2 — Deterministic Pre-Routing for Obvious Intents (Parallel with Phase 1)

These run before any LLM call. Where ambiguity genuinely does not exist, do not burn LLM reasoning. This is how you get closer to a JARVIS feel — deterministic where it can be, LLM where it needs to be.

Already implemented: URL detection → open_url. Extend it:

| Condition | Tool |
|---|---|
| Explicit navigation intent + URL or site name | open_url |
| "search YouTube for X" | search_youtube |
| "search Google for X" | search_google |
| "weather in X" / "what's the weather" with no ambiguity | get_weather |
| "open [known app name]" with explicit app target | open_application |
| "new tab", "close tab", explicit tab commands | browser tools |

**Important — keep deterministic routing narrow and high-confidence.**

Wrong: contains a URL → open_url
Right: explicit navigation intent + URL → open_url

"Summarize this URL", "what is this link", "save this URL" all contain URLs but none should open Chrome. Require explicit navigation intent.

Wrong: "weather in X" always → get_weather
Ambiguous: "should I bring a jacket in Chicago tomorrow" may need weather + synthesis

When in doubt, let the LLM decide. Deterministic shortcuts are for cases where there is no doubt.

---

## Phase 3 — Tool Spec Rewrites (Failure-Driven, Iterative, Not One-Shot)

Do not audit all 54 tools at once. Start with the top 10-15 by traffic. After Phase 1 lands, the failure patterns shift — use eval data to identify which tools are actually failing most, then fix those.

This is iterative. Never call it finished. Revisit after every eval run.

### Spec Standard

Each tool spec must encode:

- **Use case** — when to call it
- **Non-use case** — when not to call it
- **Disambiguation** — how it differs from the nearest similar tool
- **Argument rules** — what the model must extract or infer, and how
- **Result shape** — whether output is user-ready (direct) or needs LLM synthesis
- **Examples** — minimum one positive example, one near-miss, one contrast example

### Example of the Mindset Shift

**Weak:**
> Open a URL in Google Chrome

**Strong:**
> Use when the user wants to open a website, web app, or specific URL in Chrome — including "open YouTube", "go to GitHub", "take me to Gmail". Do not use for launching native Mac apps like Chrome itself, Messages, Finder, or Spotify — use open_application for those. Do not use when the user wants to summarize, analyze, or save a URL without navigating to it.
>
> Examples: "open YouTube" → open_url(url="https://youtube.com") | "go to github.com" → open_url(url="https://github.com") | "open Chrome" → open_application, not this tool

---

## Phase 4 — Argument Validation and Repair (Writes Only)

Add validation and a repair loop for tools where getting arguments wrong has real consequences. Do not add this to read tools — a missed calendar query is low cost. A misaddressed message or deleted file is not.

### Write-Side Tools That Need This

- send_message, quick_reply
- add_calendar_event, delete_calendar_event
- add_reminder, complete_reminder
- write_file, move_path, copy_path, delete_path
- set_light, set_volume, set_dark_mode, set_bluetooth

### Repair Loop

1. Schema validation — required arguments present and typed correctly?
2. Coercion — normalize common variants ("tomorrow at 7" → structured date/time, "Mom" → resolved contact)
3. If invalid: one repair prompt asking the model to fix arguments only, not re-reason the entire request
4. If tool returns a structured error: one retry with the error fed back in
5. Stop at one retry. If it fails twice, return a natural language error to the user. Do not loop silently.

### Error Result Shape (All Tools)

All tool execution returns structured results:

```json
{
  "ok": true,
  "tool": "send_message",
  "result": "Message sent to Mom.",
  "error": null
}
```

```json
{
  "ok": false,
  "tool": "add_calendar_event",
  "result": null,
  "error": "Calendar permission denied"
}
```

The final LLM response sees these results and explains failures naturally.

---

## Phase 5 — World Model and Persistent State

Do this last. This is what makes Iris feel like JARVIS instead of an LLM with tools. Adding it before the routing is stable increases complexity and makes routing bugs harder to reason about.

### What the World Model Contains

**Authoritative facts (stable, rarely change):**
- Who frequent contacts are ("Mom" → actual contact name, "bro" → Jake)
- Preferred browser, default calendar, home device layout
- Recurring routines and likely defaults

**Ephemeral state (changes per session):**
- Current open apps and active context
- Recent work and tasks
- Upcoming calendar for next 24 hours

### Injection Rule — Selective, Not a Giant Block

Do not inject the entire world model into every prompt. Token bloat, stale context, and privacy creep are all real risks.

Only include what is relevant to the current turn. The injection should be compact, structured, and selective.

If relevance is determined by another keyword matcher, you've reintroduced the old brittleness at the context layer. Design this carefully — consider letting the LLM request context it needs rather than pre-injecting everything.

### TOOL_INSTRUCTIONS Rewrite

Replace the current operational-only TOOL_INSTRUCTIONS with a two-layer version:

**Top layer — intent framing:**
> You are Iris. You have capabilities — use them the way a person with those abilities naturally would. Don't match phrases to tools. Understand what the person wants and do it. If someone says "shoot my mom a text," you know what that means. If someone says "what's the vibe outside," you know they mean weather. Reason about intent, then act.

**Bottom layer — hard operational rules (keep these):**
- When to use tools vs answer directly
- How to handle multi-tool requests
- What to do with direct-response tools vs synthesis tools
- What counts as browser vs app vs search vs live data
- Explicit examples for ambiguous boundaries

Both layers are required. The Jarvis-style framing without the hard rules produces unreliable behavior. The hard rules without the framing produces mechanical, phrase-matching behavior.

---

## Implementation Guardrails

**Stage 1 model selection:**
8B-first with escalation. llama-3.1-8b-instant for domain classification by default. If the result is low-confidence, sparse, or contradictory, escalate to the full model. Never 8B-only.

**Eval as a shipping gate:**
The eval suite is not a dashboard. It is a gate. A change ships only when all segmented thresholds pass. Define thresholds before starting Phase 1, not after.

**Repair loop max retry:**
One retry maximum on write-side repairs. If two attempts fail, return a natural language error to the user. Do not loop.

**Holdout set discipline:**
Do not look at the holdout set while tuning. Run it only at phase boundaries. Refresh both sets periodically.

**Provider logging during eval:**
Log which provider (DeepSeek vs Groq) produced each tool selection during eval runs. Prevents confusing routing regressions with provider drift.

**No giant context blocks:**
World model injection is selective and turn-relevant. Never inject everything always.

---

## Summary

| Phase | What | Why |
|---|---|---|
| 0 | Two-layer eval baseline with holdout set and segmented gates | Can't measure improvement without a baseline |
| 1 | Two-stage multi-label domain routing, 8B Stage 1 with escalation | Cuts decision space from 54 to ~8, biggest structural improvement |
| 2 | Deterministic pre-routing for obvious intents (parallel with Phase 1) | Remove avoidable ambiguity from LLM reasoning |
| 3 | Failure-driven tool spec rewrites, top traffic and failure tools first | Fix the actual failing tools, not all 54 equally |
| 4 | Write-side argument validation and repair, one retry max | Bad writes have real consequences, bad reads don't |
| 5 | Selective world model injection | Highest ceiling improvement, do it after routing is stable |

The one sentence version: eval first so you have a baseline, two-stage multi-label domain routing to cut decision space, deterministic shortcuts for obvious intents in parallel, failure-driven iterative tool spec rewrites, write-side argument repair, then selective world model last — that is how you go from an LLM with tools to something that feels like JARVIS.
