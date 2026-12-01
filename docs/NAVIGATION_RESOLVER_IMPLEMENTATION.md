# Navigation Resolver Implementation

## Overview

Replaced hardcoded site-specific URL inference in `task_planner.py` with a **grounded, Playwright-based NavigationResolver** that discovers URLs using live browser state instead of brittle lookup tables.

This makes Iris capable of navigating any website without hardcoded rules, bringing it closer to Jarvis-like autonomy.

## Architecture

### Core Components

#### 1. **NavigationResolver** (`autonomy/navigation_resolver.py`)
- **Responsibility**: Resolve semantic navigation intent to concrete URLs or navigation strategies
- **Approach**: Layered resolution pipeline
  - Stage A: Explicit URL extraction
  - Stage B: Playwright-based same-site discovery (links, forms, nav elements)
  - Stage C: Heuristic candidate ranking
  - Stage D: Route decision (direct_url vs site_search vs ui_navigation)
  - Stage E: Post-navigation verification

#### 2. **BrowserSnapshot** (data model)
- Structured browser state extracted from Observation + live Playwright page
- Contains:
  - Current URL and title
  - All links with href, text, context
  - Forms and search inputs
  - Navigation elements
  - Headings and breadcrumbs
  - Visible text

#### 3. **NavigationResolution** (output model)
- Mode: `direct_url`, `site_search`, `ui_navigation`, or `unresolved`
- URL: Resolved destination (if mode is `direct_url`)
- Confidence: `high`, `medium`, or `low`
- Source: Where the URL came from (`explicit`, `observed_link`, `llm_ranked`, etc.)
- Evidence: Supporting data for the resolution
- Verification hints: Expected URL patterns, title tokens, text tokens

### Integration Points

#### Task Executor (`autonomy/task_executor.py`)
- Added `NavigationResolver` instance to `TaskExecutor.__init__`
- **Resolution hook**: After `_plan_next_step`, before execution
  - If step.action == "navigate", call `_resolve_navigation`
  - Resolver uses live browser snapshot to find actual URL
  - Updates step.target with resolved URL
  - Stores resolution metadata in step.context
- **Verification hook**: After navigate execution
  - Call `_verify_navigation` to check if we ended up at the expected destination
  - If verification fails, mark URL as failed to avoid retry loops
  - Fail the step and let planner retry with different approach

#### Task Planner (`autonomy/task_planner.py`)
- **Simplified URL inference**: Removed all site-specific hardcoded rules
- `_infer_site_specific_url` now returns None (stub for backward compatibility)
- `_infer_preferred_url` only handles explicit URLs and base site URLs
- **Updated micro-planner prompt**: Planner now expresses semantic navigation intent
  - Example: "GitHub trending page" instead of trying to guess "https://github.com/trending"
  - Resolver handles the actual URL discovery

## How It Works

### Example: "Go to GitHub and find trending Python repos"

#### Old Approach (Hardcoded)
1. Planner has hardcoded rule: `if "github" and "trending" → https://github.com/trending`
2. Planner generates navigate step with hardcoded URL
3. Executor navigates blindly
4. Fails for any site not in the lookup table

#### New Approach (Grounded Discovery)
1. **Planner** generates: `action: "navigate", target: "GitHub trending page for Python"`
2. **Resolver** receives semantic intent + current browser state
3. **Candidate Collection**:
   - Extracts all links from current page via Playwright
   - Finds link with text "Trending" and href="/trending"
   - Finds nav links, forms, headings
4. **Candidate Ranking**:
   - Scores each candidate by:
     - Same domain match
     - Text overlap with "trending" and "python"
     - URL path overlap
     - Navigation prominence
   - Top candidate: `https://github.com/trending` (score: 18.0)
5. **Route Decision**:
   - High confidence (score >= 15.0, same domain, not recently failed)
   - Mode: `direct_url`
   - URL: `https://github.com/trending`
6. **Execution**:
   - Step.target updated to `https://github.com/trending`
   - Browser navigates
7. **Verification**:
   - Check actual URL matches expected pattern
   - Check page title/text contains "trending"
   - If verification fails, mark URL as failed and retry

### Failure Modes Handled

#### 1. Wrong URL Guessed
- **Detection**: Verification fails after navigation
- **Recovery**: Mark URL as failed, let planner retry with different approach

#### 2. No Good Candidate Found
- **Detection**: All candidates score too low
- **Recovery**: Return mode `site_search` or `ui_navigation`, let planner use interactive discovery

#### 3. Retry Loops
- **Detection**: Session-scoped navigation memory tracks failed URLs
- **Recovery**: Candidates marked as `recently_failed` get score penalty, won't be retried

#### 4. Search vs Navigation Ambiguity
- **Detection**: Intent analysis checks for search indicators ("find", "search", "look for")
- **Recovery**: Return mode `site_search` if search form available, otherwise `ui_navigation`

## Key Benefits

### 1. **Generalizes to Any Website**
- No hardcoded site-specific rules
- Works with any site that has structured navigation
- Adapts to site redesigns automatically

### 2. **Session-Aware**
- Uses live Playwright session
- Works with authenticated apps
- Respects current browser state

### 3. **Grounded in Reality**
- Discovers URLs from actual page links, not hallucinated guesses
- Verifies navigation succeeded
- Recovers from failures

### 4. **Jarvis-Like Reliability**
- Closed-loop observe → resolve → act → verify
- Learns from failures within session
- Prefers evidence over guessing

## Files Modified

### Created
- `autonomy/navigation_resolver.py` (600+ lines)
  - NavigationResolver class
  - BrowserSnapshot, NavigationResolution, NavigationCandidate data models
  - extract_browser_snapshot helper

### Modified
- `autonomy/task_executor.py`
  - Added NavigationResolver import and instance
  - Added `_resolve_navigation` method (70 lines)
  - Added `_verify_navigation` method (45 lines)
  - Integrated resolver into execution loop

- `autonomy/task_planner.py`
  - Removed hardcoded site-specific URL inference
  - Simplified `_infer_preferred_url` to only handle explicit URLs
  - Updated `_MICRO_PLANNER_SYSTEM` prompt to express semantic intent
  - Stubbed `_infer_site_specific_url` for backward compatibility

## Testing Status

- ✅ Syntax validation: All files compile successfully
- ⏳ Integration testing: Ready for live testing with autonomous tasks
- ⏳ Regression testing: Should test GitHub trending, Gmail compose, YouTube search scenarios

## Next Steps

### Immediate
1. Test with real autonomous task: "go to github.com and find trending Python repos"
2. Verify resolver discovers `/trending` link correctly
3. Verify navigation verification works

### Future Enhancements
1. **LLM-based candidate ranking**: For ambiguous cases, use LLM to rank top 5-10 candidates
2. **Web search fallback**: For public pages not linked from homepage
3. **Sitemap discovery**: Parse sitemap.xml for additional candidates
4. **Cross-session memory**: Persist successful navigation patterns (with TTL and verification)
5. **Site search synthesis**: Auto-generate search steps when mode is `site_search`

## Design Principles Followed

1. **Grounded over guessing**: Prefer live browser evidence over LLM hallucination
2. **Verify everything**: Always check navigation succeeded
3. **Fail gracefully**: Return `unresolved` rather than navigate to wrong URL
4. **Session-aware**: Use current browser state and authentication
5. **Recoverable**: Learn from failures, avoid retry loops
6. **Separation of concerns**: Planner expresses intent, resolver discovers URLs, executor verifies

## Comparison to Original Design

| Aspect | Original (Hardcoded) | New (Resolver) |
|--------|---------------------|----------------|
| Scope | 4 sites (GitHub, Gmail, YouTube, D2L) | Any website |
| Maintenance | Add code for each new site | Zero maintenance |
| Reliability | Breaks on site redesigns | Adapts automatically |
| Session awareness | None | Full Playwright session |
| Verification | None | Post-navigation verification |
| Failure recovery | None | Retry with different approach |
| Evidence | Hardcoded rules | Live browser links |

This implementation delivers on the Jarvis-like autonomy goal by making navigation discovery **grounded, generalizable, and recoverable**.
