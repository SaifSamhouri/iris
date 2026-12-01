"""
Task planner — hierarchical planning for autonomous tasks.

Generates macro phase plans and micro step plans using LLM reasoning.
"""

import json
import logging
import re
from typing import List, Optional
from urllib.parse import quote_plus, urlparse

from autonomy.task_models import (
    TaskPlan,
    TaskPhase,
    TaskStep,
    BackendType,
    RiskLevel,
)
from autonomy.action_validator import validate_action
from capabilities.browser import normalize_website_url
from capabilities.common import safe_groq_completion, parse_llm_json

import anthropic as _anthropic

def _haiku_completion(system: str, user: str, max_tokens: int = 300) -> str:
    """Single-turn Anthropic Haiku call. Returns the text content string."""
    client = _anthropic.Anthropic()
    msg = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
    )
    return msg.content[0].text.strip()

logger = logging.getLogger("iris.autonomy.planner")

_EXPLICIT_URL_RE = re.compile(
    r"(https?://[^\s'\"<>]+|www\.[^\s'\"<>]+|(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}(?:/[^\s'\"<>]*)?)",
    re.I,
)
_NAVIGATION_INTENT_RE = re.compile(
    r"\b(?:go\s+to|open|navigate\s+to|visit|load|take\s+me\s+to|pull\s+up|bring\s+up)\b",
    re.I,
)
_SITE_HINT_BASE_URLS = {
    "github.com": "https://github.com",
    "github": "https://github.com",
    "youtube.com": "https://www.youtube.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "mail.google.com": "https://mail.google.com",
    "d2l": "https://d2l.msu.edu/d2l/home",
}


_MACRO_PLANNER_SYSTEM = """You are a task planning assistant for Iris, an autonomous AI agent.

Given a high-level goal, break it down into 3-7 ordered phases that Iris should execute.

Return ONLY a JSON object with this structure:
{
  "phases": [
    {
      "objective": "brief phase description",
      "success_criteria": "how to know this phase succeeded",
      "backend": "playwright" | "native_ui" | "screen_fallback" | "hybrid",
      "risk_level": "safe" | "low" | "medium" | "high" | "critical",
      "requires_credentials": true | false
    }
  ]
}

Rules:
- Keep phases small and focused
- Prefer "playwright" backend for web tasks
- Use "native_ui" for macOS app control
- Use "screen_fallback" only when structure is unavailable
- Mark credential phases as requires_credentials: true
- Mark destructive/irreversible actions as high or critical risk
- Safe/low risk: navigation, reading, searching
- Medium risk: filling forms, clicking buttons
- High risk: submitting assignments, sending messages, purchases
- Critical risk: deleting data, irreversible financial actions
"""


_MICRO_PLANNER_SYSTEM = """You are a step planner for Iris, an autonomous AI agent.

Given the current phase objective, observation, and history, plan the next single action.

Return ONLY a JSON object:
{
  "action": "navigate" | "click" | "fill" | "press_key" | "wait" | "extract" | "submit" | "done",
  "target": "TYPED TARGET (see rules below)",
  "context": {"key": "value"},
  "risk_level": "safe" | "low" | "medium" | "high" | "critical",
  "requires_approval": true | false,
  "reasoning": "brief explanation of this step and next 2-3 expected steps"
}

CRITICAL: Follow the typed action contract:

navigate:
  - target MUST be a concrete URL (e.g., "https://github.com/trending")
  - Do NOT use semantic destinations like "trending page"
  - The navigation resolver will provide the URL if you specify a semantic intent in reasoning

click:
  - target MUST be a CSS selector (e.g., "[data-testid='post-card']", ".upvote-button", "#submit-btn")
  - Use context.fallback_text for text-based fallback (e.g., {"fallback_text": "Sign In"})
  - Do NOT use bare text as target

fill:
  - target MUST be a CSS selector (e.g., "#email", "[name='username']", ".search-input")
  - Value goes in context.value (e.g., {"value": "user@example.com"})
  - Do NOT use placeholder text as target

wait:
  - target MUST be "load" | "networkidle" | "selector:CSS" | "text:TEXT" | "url:URL"
  - Examples: "load", "selector:[data-loaded='true']", "text:Welcome", "url:/dashboard"

extract:
  - target MUST be "url" | "title" | "text" | "links" | "forms" | "all" | CSS_SELECTOR
  - For custom extraction, provide a CSS selector

press_key:
  - target MUST be a key name (e.g., "Enter", "Tab", "Escape")

submit:
  - target is optional form selector (e.g., "#login-form" or "")

done:
  - target is empty ""
  - Put result message in context.result if needed

GROUNDED TARGETING (apply when "Interactive elements" list is present in the observation):
- The list format is: [idx] type: label  selector=CSS_SELECTOR
  Example: [2] button: Sign In  selector=#sign-in-btn
  Example: [5] link: Log In  selector=#loginUrl1
  Example: [3] input: username  selector=[name="username"]
  Example: [7] link: My Courses  (no selector — use element_index=7)
- For click: copy the selector shown directly into target (e.g. target="#sign-in-btn"), AND set context.element_index to the number
- For fill: copy the selector shown directly into target (e.g. target='[name="username"]'), AND set context.element_index
- If no selector is shown (says "no selector"), set target="" and use only context.element_index and context.fallback_text
- NEVER invent a selector not shown in the list — copy it exactly as shown
- ALWAYS prefer the shown selector over any guessed selector like [data-testid='...']
- If no matching element is in the list, use action "extract" target "all" to re-observe first

COMPLETION SIGNALS — emit action=done immediately when you see any of these:
- Phase is "log in" / "authenticate" and page shows "Log Out", a user avatar, or a logged-in dashboard → you are already logged in, task is done
- Phase is "navigate to X" and current URL is already on X → navigation is done
- Phase is "find information" and the observation already contains the answer → extract it and emit done
- NEVER click "Log Out", "Sign Out", or "Log In" to verify login state — seeing them is enough evidence

General rules:
- Plan ONE action at a time
- Set requires_approval: true for high/critical risk actions
- Set action to "done" if phase objective is already met
- In reasoning, explain this step AND the next 2-3 steps you anticipate
"""


def _extract_current_url(observation_summary: str) -> Optional[str]:
    match = re.search(r"^URL:\s*(\S+)", observation_summary or "", re.MULTILINE)
    if not match:
        return None
    return match.group(1).strip().rstrip(".,!?")


def _normalize_url(url: str) -> Optional[str]:
    normalized = normalize_website_url((url or "").strip().rstrip(".,!?"), assume_dot_com=False)
    if not normalized:
        return None
    return normalized.rstrip("/")


def _base_url(url: str) -> Optional[str]:
    normalized = _normalize_url(url)
    if not normalized:
        return None
    parsed = urlparse(normalized)
    if not parsed.scheme or not parsed.netloc:
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def _same_domain(left: str, right: str) -> bool:
    left_base = _base_url(left)
    right_base = _base_url(right)
    return bool(left_base and right_base and left_base == right_base)


def _url_matches(current_url: str, target_url: str) -> bool:
    current = _normalize_url(current_url)
    target = _normalize_url(target_url)
    if not current or not target:
        return False
    return (
        current == target
        or current.startswith(target + "?")
        or current.startswith(target + "#")
    )


def _extract_explicit_url(*texts: str) -> Optional[str]:
    for text in texts:
        for match in _EXPLICIT_URL_RE.finditer(text or ""):
            candidate = _normalize_url(match.group(1))
            if candidate:
                return candidate
    return None


def _infer_base_url(target_sites: Optional[List[str]], current_url: Optional[str], *texts: str) -> Optional[str]:
    for site in target_sites or []:
        # Preserve path when a full hint URL is stored (e.g. https://d2l.msu.edu/d2l/home)
        normalized = _normalize_url(site)
        if normalized:
            return normalized

    joined = "\n".join(text or "" for text in texts).lower()
    for hint in sorted(_SITE_HINT_BASE_URLS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(hint)}\b", joined):
            return _SITE_HINT_BASE_URLS[hint]

    if current_url:
        return _base_url(current_url)

    return None


def _root_domain(netloc: str) -> str:
    """Return the root eTLD+1 of a netloc (e.g. 'd2l.msu.edu' → 'msu.edu')."""
    parts = netloc.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else netloc


def _infer_preferred_url(
    phase: TaskPhase,
    observation_summary: str,
    task_goal: str,
    target_sites: Optional[List[str]],
) -> Optional[str]:
    """
    Infer the preferred URL for a navigation step.

    Priority:
    1. Site hint from target_sites or _SITE_HINT_BASE_URLS (authoritative)
    2. Explicit URL extracted from task_goal only (not from LLM-generated phase text)
    3. Base URL from hint (when clear navigation intent exists)
    """
    current_url = _extract_current_url(observation_summary)

    # --- Compute the authoritative hint URL from target_sites / keyword registry ---
    hint_url = _infer_base_url(
        target_sites,
        current_url,
        task_goal,
    )

    # --- Explicit URL from the user's goal, with phase objective as fallback ---
    # task_goal is authoritative (user-typed). phase.objective is LLM-generated
    # so we trust it only when task_goal has no explicit URL of its own.
    explicit_url = _extract_explicit_url(task_goal) or _extract_explicit_url(phase.objective or "")

    # If a hint exists, it wins unless the explicit URL is a more specific path
    # on the exact same host (e.g. hint=example.com, explicit=example.com/dashboard).
    if hint_url:
        if explicit_url:
            hint_parsed = urlparse(hint_url)
            explicit_parsed = urlparse(explicit_url)
            hint_root = _root_domain(hint_parsed.netloc)
            explicit_root = _root_domain(explicit_parsed.netloc)
            if explicit_root == hint_root and explicit_url != hint_url:
                hint_netloc = hint_parsed.netloc.lower()
                explicit_netloc = explicit_parsed.netloc.lower()
                hint_path = hint_parsed.path.rstrip("/")
                explicit_path = explicit_parsed.path.rstrip("/")
                # Same host and explicit path extends hint path → explicit is more specific
                if (hint_netloc == explicit_netloc and
                        (hint_path in ("", "/") or explicit_path.startswith(hint_path + "/"))):
                    logger.debug(
                        "Explicit URL %s is more specific than hint %s — preferring explicit",
                        explicit_url, hint_url,
                    )
                    return explicit_url
                # Different host or unrelated path → hint wins (prevents hallucination)
                logger.debug(
                    "Hint URL %s overrides explicit URL %s (same root domain)",
                    hint_url, explicit_url,
                )
                return hint_url
            if explicit_root != hint_root:
                # Explicit URL is on a completely different domain — trust the hint
                logger.debug(
                    "Hint URL %s overrides off-domain explicit URL %s",
                    hint_url, explicit_url,
                )
                return hint_url
        # No conflicting explicit URL — return hint if not already on it
        phase_criteria = phase.success_criteria or ""
        combined_text = " ".join(p for p in (phase.objective, phase_criteria, task_goal) if p)
        if _NAVIGATION_INTENT_RE.search(combined_text) or not current_url:
            if current_url and _url_matches(current_url, hint_url):
                return None  # Already at the exact target — no navigation needed
            return hint_url

    # No hint — fall back to explicit URL from goal text
    if explicit_url:
        return explicit_url

    return None


def _infer_site_specific_url(base_url: Optional[str], *texts: str) -> Optional[str]:
    """
    Site-specific URL inference has been moved to NavigationResolver.
    
    This function is kept as a stub for backward compatibility but returns None.
    The executor-side resolver now handles all URL discovery using live browser state.
    """
    return None


def _recent_failed_navigation(step_history: List[TaskStep], target_url: str) -> bool:
    target = _normalize_url(target_url)
    if not target:
        return False

    for step in reversed(step_history[-2:]):
        if step.action != "navigate":
            continue
        if _normalize_url(step.target) == target and not step.ok:
            return True

    return False


def _sanitize_plan_phases(plan: TaskPlan, resolved_sites: List[str], goal: str) -> None:
    """
    Scrub hallucinated URLs from LLM-generated phase objectives and success criteria.

    For every URL the LLM embedded in phase text, if it shares a root domain with a
    known site hint but is NOT the hint URL itself, replace it with the hint URL.
    This prevents wrong paths like msu.edu/about/facts from poisoning the planner.
    """
    hint_url = _infer_base_url(resolved_sites, None, goal)
    if not hint_url:
        return

    hint_netloc = urlparse(hint_url).netloc
    hint_root = _root_domain(hint_netloc)

    def _fix_text(text: str) -> str:
        if not text:
            return text
        def _replace_url(m: re.Match) -> str:
            raw = m.group(1)
            candidate = _normalize_url(raw)
            if not candidate:
                return m.group(0)
            cand_root = _root_domain(urlparse(candidate).netloc)
            if cand_root == hint_root and candidate.rstrip("/") != hint_url.rstrip("/"):
                logger.warning(
                    "Sanitizing hallucinated URL '%s' → '%s' in phase text",
                    candidate, hint_url,
                )
                return m.group(0).replace(raw, hint_url)
            return m.group(0)
        return _EXPLICIT_URL_RE.sub(_replace_url, text)

    for phase in plan.phases:
        phase.objective = _fix_text(phase.objective)
        phase.success_criteria = _fix_text(phase.success_criteria)


_CLASSIFY_GOAL_SYSTEM = """
You are a goal classifier for an academic task automation system.

Given a user goal, identify whether it is an academic/homework task and extract metadata.

Return ONLY a JSON object:
{
  "is_academic": true | false,
  "platform": "d2l" | "local_code" | "zybooks" | "codio" | "unknown",
  "course": "course name if mentioned, else null",
  "assignment": "assignment name or number if mentioned, else null",
  "task_type": "essay" | "short_answer" | "code" | "quiz" | "discussion" | "mixed" | "unknown",
  "should_submit": true | false,
  "word_count": null or integer,
  "local_paths": [],
  "submission_target": "d2l" | null
}

Rules:
- is_academic: true when the goal involves homework, assignment, quiz, exam, lab, or course submission
- platform: "d2l" if D2L/Brightspace/desire2learn mentioned or implied; "local_code" if a local file/script/project to fix, run, or test; "zybooks" if ZyBooks; "codio" if Codio
- should_submit: true only if goal explicitly says submit, turn in, hand in, or upload to LMS
- submission_target: "d2l" if D2L or Brightspace is the intended submission destination, else null
- local_paths: list any explicit absolute or relative filesystem paths mentioned
"""


def _classify_goal(goal: str) -> dict:
    """
    Classify a goal as academic or not and extract platform/assignment metadata.

    Returns a dict with keys: is_academic, platform, course, assignment, task_type,
    should_submit, word_count, local_paths, submission_target.
    Safe defaults are returned on any error.
    """
    _default: dict = {
        "is_academic": False,
        "platform": "unknown",
        "course": None,
        "assignment": None,
        "task_type": "unknown",
        "should_submit": False,
        "word_count": None,
        "local_paths": [],
        "submission_target": None,
    }
    try:
        raw = _haiku_completion(
            system=_CLASSIFY_GOAL_SYSTEM,
            user=f"Classify this goal:\n{goal}",
            max_tokens=300,
        )
        data = parse_llm_json(raw)
        result = {**_default, **data}
        result["local_paths"] = result.get("local_paths") or []
        result["is_academic"] = bool(result.get("is_academic"))
        result["should_submit"] = bool(result.get("should_submit"))
        # Let the registry heuristic override an "unknown" LLM platform guess
        try:
            from autonomy.academic_handlers.registry import classify_platform as _cp
            if result["platform"] == "unknown":
                hp = _cp(goal)
                if hp != "unknown":
                    result["platform"] = hp
                    if not result["is_academic"]:
                        result["is_academic"] = True
        except Exception:
            pass
        return result
    except Exception as exc:
        logger.warning("_classify_goal failed, using heuristics: %s", exc)
        try:
            from autonomy.academic_handlers.registry import classify_platform as _cp
            hp = _cp(goal)
            _default["platform"] = hp
            _default["is_academic"] = hp != "unknown"
        except Exception:
            pass
        return _default


def build_academic_phase_plan(classification: dict) -> TaskPlan:
    """
    Build a deterministic phase plan from a goal classification dict.

    Each phase is stamped with phase_type, platform, and handler_key so the
    executor can delegate to the correct AcademicHandler instead of falling
    through to generic LLM micro-planning.
    """
    platform = classification.get("platform", "unknown")
    handler_key = platform if platform != "unknown" else "d2l"
    course = classification.get("course")
    assignment = classification.get("assignment")
    task_type = classification.get("task_type", "unknown")
    should_submit = classification.get("should_submit", False)
    word_count = classification.get("word_count")
    local_paths: List[str] = classification.get("local_paths") or []
    submission_target = classification.get("submission_target")

    phases: List[TaskPhase] = []
    idx_counter = [0]

    def _phase(
        phase_type: str,
        objective: str,
        success_criteria: str,
        risk: RiskLevel = RiskLevel.LOW,
        requires_creds: bool = False,
        override_handler_key: Optional[str] = None,
        **kwargs,
    ) -> TaskPhase:
        i = idx_counter[0]
        idx_counter[0] += 1
        return TaskPhase(
            phase_id=f"phase_{i}",
            objective=objective,
            success_criteria=success_criteria,
            backend=BackendType.PLAYWRIGHT,
            risk_level=risk,
            requires_credentials=requires_creds,
            phase_type=phase_type,
            platform=platform,
            handler_key=override_handler_key or handler_key,
            course_name=course,
            assignment_name=assignment,
            **kwargs,
        )

    if platform == "d2l":
        phases.append(_phase(
            "bootstrap_source",
            objective="Navigate to D2L and authenticate",
            success_criteria="D2L course homepage is visible and user is logged in",
            requires_creds=True,
            risk=RiskLevel.LOW,
        ))
        phases.append(_phase(
            "locate_assignment",
            objective=(
                f"Open course '{course or 'target course'}' and locate "
                f"assignment '{assignment or 'target assignment'}'"
            ),
            success_criteria="Assignment page is open and instructions are visible",
            risk=RiskLevel.LOW,
        ))
        phases.append(_phase(
            "read_assignment",
            objective="Extract assignment instructions and ingest any attachments",
            success_criteria="Assignment description stored in session context",
            risk=RiskLevel.SAFE,
        ))

    elif platform == "local_code":
        local_desc = ", ".join(local_paths) if local_paths else "local files"
        phases.append(_phase(
            "bootstrap_source",
            objective=f"Locate and read local code: {local_desc}",
            success_criteria="Target files identified and contents readable",
            risk=RiskLevel.SAFE,
            local_path=local_paths[0] if local_paths else None,
        ))
        phases.append(_phase(
            "read_assignment",
            objective="Read assignment context and understand requirements",
            success_criteria="Requirements stored in session context",
            risk=RiskLevel.SAFE,
        ))

    else:
        phases.append(_phase(
            "bootstrap_source",
            objective=f"Navigate to {platform} and authenticate if required",
            success_criteria="Platform is accessible",
            requires_creds=True,
            risk=RiskLevel.LOW,
        ))
        phases.append(_phase(
            "locate_assignment",
            objective=f"Find assignment '{assignment or 'target assignment'}'",
            success_criteria="Assignment page is open",
            risk=RiskLevel.LOW,
        ))
        phases.append(_phase(
            "read_assignment",
            objective="Extract assignment instructions",
            success_criteria="Assignment description stored in session context",
            risk=RiskLevel.SAFE,
        ))

    needs_research = (
        task_type in ("essay", "short_answer", "mixed", "unknown")
        and platform != "local_code"
    )
    if needs_research:
        phases.append(_phase(
            "research",
            objective=f"Research relevant information for: {assignment or 'the assignment'}",
            success_criteria="3-5 relevant sources gathered and findings stored",
            risk=RiskLevel.SAFE,
            max_sources=5,
        ))

    if task_type == "code" or platform == "local_code":
        phases.append(_phase(
            "write_or_fix",
            objective="Write or fix the code solution",
            success_criteria="Code file written to output directory",
            risk=RiskLevel.LOW,
            document_type="code",
        ))
        phases.append(_phase(
            "test_code",
            objective="Run and verify the code solution",
            success_criteria="Code executes without errors",
            risk=RiskLevel.LOW,
        ))
    else:
        phases.append(_phase(
            "write_or_fix",
            objective=f"Write the {task_type or 'assignment'} response",
            success_criteria="Document written and saved to output directory",
            risk=RiskLevel.LOW,
            document_type=task_type,
            word_count_target=word_count,
        ))

    if should_submit:
        sub_platform = submission_target or platform
        sub_handler = sub_platform if sub_platform not in ("unknown", None) else handler_key
        phases.append(_phase(
            "submit",
            objective=(
                f"Upload and submit the completed work to "
                f"{sub_platform.upper() if sub_platform else 'the LMS'}"
            ),
            success_criteria="Submission prepared and awaiting final user approval before submit",
            risk=RiskLevel.HIGH,
            requires_creds=(sub_platform == "d2l"),
            override_handler_key=sub_handler,
            submission_target=sub_platform,
        ))

    plan = TaskPlan(phases=phases)
    logger.info(
        "Built academic phase plan: platform=%s phases=%d types=%s",
        platform,
        len(phases),
        [p.phase_type for p in phases],
    )
    return plan


_RESEARCH_QUERY_SYSTEM = """
You are a research assistant. Given an assignment description and goal, generate 3-5 focused
web search queries that would help gather information to complete the assignment.

Return ONLY a JSON object:
{"queries": ["query 1", "query 2", ...]}

Rules:
- Queries should be specific and information-rich
- Mix factual lookups with conceptual questions
- Avoid queries about the LMS or submission process
- Keep each query under 10 words
"""


def generate_research_queries(assignment_description: str, goal: str) -> List[str]:
    """
    Generate 3-5 focused web search queries for an assignment.

    Args:
        assignment_description: Extracted assignment instructions.
        goal: Original user goal.

    Returns:
        List of query strings (3-5 items). Empty list on failure.
    """
    try:
        user_content = (
            f"Goal: {goal}\n\n"
            f"Assignment description:\n{assignment_description[:2000]}"
        )
        raw = _haiku_completion(
            system=_RESEARCH_QUERY_SYSTEM,
            user=user_content,
            max_tokens=200,
        )
        data = parse_llm_json(raw)
        queries = data.get("queries", [])
        if isinstance(queries, list):
            return [str(q) for q in queries[:5]]
        return []
    except Exception as exc:
        logger.warning("generate_research_queries failed: %s", exc)
        return []


def plan_task_phases(goal: str, target_sites: List[str], target_apps: List[str]) -> TaskPlan:
    """
    Generate a macro phase plan for a task.

    Args:
        goal: High-level task description
        target_sites: Known target websites
        target_apps: Known target applications

    Returns:
        TaskPlan with ordered phases
    """
    # --- Academic goal detection: use deterministic handler-keyed planner ---
    try:
        classification = _classify_goal(goal)
        if classification.get("is_academic"):
            logger.info(
                "Academic goal detected (platform=%s) — using deterministic academic planner",
                classification.get("platform"),
            )
            return build_academic_phase_plan(classification)
    except Exception as exc:
        logger.warning(
            "Academic classification failed, falling back to generic planner: %s", exc
        )
    # --- Generic LLM macro-planner ---
    context_parts = [f"Goal: {goal}"]

    # Resolve site hints for bare keywords (e.g. "d2l" → "https://d2l.msu.edu")
    resolved_sites = list(target_sites or [])
    hint_url = _infer_base_url(target_sites, None, goal)
    if hint_url and hint_url not in resolved_sites:
        resolved_sites.append(hint_url)

    if resolved_sites:
        context_parts.append(f"Target sites (use these exact URLs): {', '.join(resolved_sites)}")
    if target_apps:
        context_parts.append(f"Target apps: {', '.join(target_apps)}")

    user_content = "\n".join(context_parts) + "\n\nGenerate the phase plan."

    try:
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[
                {"role": "system", "content": _MACRO_PLANNER_SYSTEM},
                {"role": "user", "content": user_content},
            ],
            max_tokens=800,
        )

        raw = response.choices[0].message.content.strip()
        data = parse_llm_json(raw)

        phases = []
        for i, phase_data in enumerate(data.get("phases", [])):
            phase = TaskPhase(
                phase_id=f"phase_{i}",
                objective=phase_data.get("objective", f"Phase {i}"),
                success_criteria=phase_data.get("success_criteria", "Phase completed"),
                backend=BackendType(phase_data.get("backend", "playwright")),
                risk_level=RiskLevel(phase_data.get("risk_level", "low")),
                requires_credentials=phase_data.get("requires_credentials", False),
            )
            phases.append(phase)

        plan = TaskPlan(phases=phases)

        # Scrub hallucinated URLs from LLM-generated phase text
        _sanitize_plan_phases(plan, resolved_sites, goal)

        logger.info("Generated task plan with %d phases", len(phases))
        for phase in phases:
            logger.debug(
                "  Phase %s: %s (backend=%s risk=%s)",
                phase.phase_id,
                phase.objective,
                phase.backend.value,
                phase.risk_level.value,
            )

        return plan

    except Exception as exc:
        logger.error("Failed to generate task plan: %s", exc)
        # Fallback: single-phase plan
        return TaskPlan(
            phases=[
                TaskPhase(
                    phase_id="phase_0",
                    objective=goal,
                    success_criteria="Task completed",
                    backend=BackendType.PLAYWRIGHT,
                    risk_level=RiskLevel.MEDIUM,
                )
            ]
        )


def _build_failure_memory(step_history: List[TaskStep]) -> str:
    """
    Build a structured failure memory from step history.

    Separates successes from failures, emphasizes what failed and why,
    so the planner can reason about what approaches to avoid.
    """
    if not step_history:
        return ""

    failures = [s for s in step_history if not s.ok and s.executed]
    successes = [s for s in step_history if s.ok and s.executed]

    lines = []

    if successes:
        lines.append("Completed steps:")
        for s in successes[-3:]:
            lines.append(f"  ✓ {s.action} '{s.target}'")

    if failures:
        lines.append("Failed approaches — DO NOT retry these:")
        for s in failures:
            lines.append(f"  ✗ {s.action} '{s.target}' → {s.error or 'unknown error'}")
        lines.append("You must try a DIFFERENT approach than any of the above.")

    return "\n".join(lines) + "\n" if lines else ""


_AUTH_PATH_RE = re.compile(
    r"/(login|loginh|auth|sso|saml|cas|signin|sign-in|log-in|session/new|oauth|openid)",
    re.I,
)


def _is_auth_handoff(current_url: Optional[str], preferred_url: Optional[str]) -> bool:
    """
    Return True if current_url looks like an auth/login handoff on the way
    to preferred_url — meaning the planner should NOT force a fresh navigate.

    Conditions (any one is sufficient):
    - current URL path contains a login/auth segment
    - current URL host is an auth subdomain (auth.*, sso.*, login.*) of the
      same root domain as preferred_url
    """
    if not current_url or not preferred_url:
        return False

    if _AUTH_PATH_RE.search(current_url):
        logger.debug("Auth handoff detected (path): %s", current_url)
        return True

    cur_parsed = urlparse(current_url)
    pref_parsed = urlparse(preferred_url)
    cur_host = cur_parsed.netloc.lower()
    pref_root = _root_domain(pref_parsed.netloc.lower())

    if _root_domain(cur_host) == pref_root:
        # Same root domain — check if host starts with an auth-style label
        auth_prefixes = ("auth.", "sso.", "login.", "signin.", "idp.", "cas.", "adfs.")
        if any(cur_host.startswith(p) for p in auth_prefixes):
            logger.debug("Auth handoff detected (auth subdomain): %s → %s", cur_host, pref_root)
            return True

    return False


def plan_next_step(
    phase: TaskPhase,
    observation_summary: str,
    step_history: List[TaskStep],
    task_goal: str = "",
    target_sites: Optional[List[str]] = None,
) -> Optional[TaskStep]:
    """
    Plan the next single step within a phase.

    Args:
        phase: Current phase
        observation_summary: Current observation
        step_history: Recent steps taken
        task_goal: High-level task description
        target_sites: Known target websites

    Returns:
        TaskStep or None if planning failed
    """
    target_sites = target_sites or []
    history_text = _build_failure_memory(step_history)

    current_url = _extract_current_url(observation_summary)
    preferred_url = _infer_preferred_url(phase, observation_summary, task_goal, target_sites)
    if (
        phase.backend in (BackendType.PLAYWRIGHT, BackendType.HYBRID)
        and preferred_url
        and not _url_matches(current_url, preferred_url)
        and not _recent_failed_navigation(step_history, preferred_url)
        and not _is_auth_handoff(current_url, preferred_url)
    ):
        step = TaskStep(
            step_id=f"step_{len(step_history)}",
            phase_id=phase.phase_id,
            action="navigate",
            target=preferred_url,
            context={"planner_hint": "direct_url", "current_url": current_url or ""},
            backend=phase.backend,
            risk_level=RiskLevel.SAFE,
            requires_approval=False,
        )
        logger.debug("Planner override: navigate directly to %s", preferred_url)
        return step

    user_parts = []
    if task_goal:
        user_parts.append(f"Task goal: {task_goal}")
    if target_sites:
        user_parts.append(f"Known target sites: {', '.join(target_sites)}")
    user_parts.append(f"Phase objective: {phase.objective}")
    user_parts.append(f"Success criteria: {phase.success_criteria}")
    if history_text:
        user_parts.append(history_text.rstrip())
    user_parts.append(f"Current observation:\n{observation_summary}")
    if preferred_url:
        user_parts.append(f"Preferred direct URL: {preferred_url}")
    user_parts.append(
        "What is the next single action?\n"
        "IMPORTANT: If the observation already contains enough information to satisfy the task goal, "
        "emit action=done immediately with the answer in context.result. Do NOT extract or navigate further."
    )
    if "Interactive elements" in observation_summary:
        user_parts.append(
            "Note: Use the numbered Interactive elements list above — pick elements by index, "
            "set context.element_index to the chosen number. Do NOT invent selectors."
        )
    user_content = "\n\n".join(part for part in user_parts if part)

    try:
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[
                {"role": "system", "content": _MICRO_PLANNER_SYSTEM},
                {"role": "user", "content": user_content},
            ],
            max_tokens=400,
        )

        
        raw = response.choices[0].message.content.strip()
        data = parse_llm_json(raw)
        
        action = data.get("action", "click")
        target = data.get("target", "")

        # If LLM generated a navigate URL that doesn't match the known site hint,
        # override it so we don't land on the wrong page (e.g. msu.edu/about/facts)
        if action == "navigate" and preferred_url:
            from urllib.parse import urlparse as _up
            llm_root = ".".join(_up(target).netloc.split(".")[-2:]) if target else ""
            hint_root = ".".join(_up(preferred_url).netloc.split(".")[-2:]) if preferred_url else ""
            if hint_root and llm_root != hint_root:
                logger.warning(
                    "LLM navigate target %s doesn't match site hint %s — overriding",
                    target, preferred_url,
                )
                target = preferred_url

        step = TaskStep(
            step_id=f"step_{len(step_history)}",
            phase_id=phase.phase_id,
            action=action,
            target=target,
            context=data.get("context", {}),
            backend=phase.backend,
            risk_level=RiskLevel(data.get("risk_level", "low")),
            requires_approval=data.get("requires_approval", False),
        )

        # Validate action conforms to typed contract
        is_valid, error_msg = validate_action(step.action, step.target, step.context)
        if not is_valid:
            logger.error("Action validation failed: %s", error_msg)
            logger.error("LLM output: %s", raw)
            return None
        
        logger.debug(
            "Planned step: %s '%s' (risk=%s approval=%s)",
            step.action,
            step.target,
            step.risk_level.value,
            step.requires_approval,
        )
        
        return step
    
    except Exception as exc:
        logger.error("Failed to plan next step: %s", exc)
        return None


_REFLECTION_SYSTEM = """You are a browser automation agent that just failed a step.
Reason carefully about WHY it failed and propose a DIFFERENT approach.

Rules:
- Do NOT suggest the same action + target that just failed
- Think about what the page state implies — maybe a different selector, different route, or different strategy entirely
- If the task is impossible or the page is in a broken state, set action to "done" with an explanation in context.result
- Output valid JSON only

Output format:
{
  "reasoning": "why the previous approach failed and what to try instead",
  "action": "navigate|click|fill|wait|extract|done",
  "target": "...",
  "context": {}
}"""


def reflect_on_failure(
    failed_step: TaskStep,
    failure_reason: str,
    observation_summary: str,
    phase: TaskPhase,
    task_goal: str,
    step_history: Optional[List[TaskStep]] = None,
) -> Optional[TaskStep]:
    """
    Reflect on a failed step and propose a genuinely different approach.

    Args:
        failed_step: The step that failed
        failure_reason: Why it failed
        observation_summary: Current page state
        phase: Current phase
        task_goal: Overall task goal

    Returns:
        A new TaskStep with a different approach, or None if recovery is impossible
    """
    failure_memory = _build_failure_memory(step_history or [])
    user_content = "\n\n".join(filter(None, [
        f"Task goal: {task_goal}",
        f"Phase objective: {phase.objective}",
        failure_memory,
        f"Most recent failure: {failed_step.action} '{failed_step.target}' → {failure_reason}",
        f"Current page state:\n{observation_summary}",
        "What is a DIFFERENT approach to make progress on this phase? Avoid ALL failed approaches listed above.",
    ]))

    try:
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[
                {"role": "system", "content": _REFLECTION_SYSTEM},
                {"role": "user", "content": user_content},
            ],
            max_tokens=150,
        )

        raw = response.choices[0].message.content.strip()
        data = parse_llm_json(raw)

        new_action = data.get("action", "")
        new_target = data.get("target", "")

        # Reject if same action+target as what just failed
        if new_action == failed_step.action and new_target == failed_step.target:
            logger.warning("Reflection returned same action — ignoring")
            return None

        step = TaskStep(
            step_id=f"step_reflect_{failed_step.step_id}",
            phase_id=phase.phase_id,
            action=new_action,
            target=new_target,
            context=data.get("context", {}),
            backend=phase.backend,
            risk_level=RiskLevel.LOW,
            requires_approval=False,
        )

        logger.info(
            "Reflection: switching from %s '%s' → %s '%s' (reason: %s)",
            failed_step.action, failed_step.target,
            new_action, new_target,
            data.get("reasoning", "")[:80],
        )
        return step

    except Exception as exc:
        logger.error("reflect_on_failure error: %s", exc)
        return None
