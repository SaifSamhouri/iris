"""
Navigation resolver — grounded URL discovery for autonomous web tasks.

Replaces hardcoded site-specific routing with Playwright-based discovery,
semantic ranking, and verification.
"""

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional, Dict, Any
from urllib.parse import urlparse, urljoin, quote_plus

from capabilities.common import safe_groq_completion, parse_llm_json

logger = logging.getLogger("iris.autonomy.navigation_resolver")


def _is_specific_url(url: str) -> bool:
    """Return True only if URL has a non-trivial path (not just a bare domain)."""
    parsed = urlparse(url)
    path = parsed.path.strip("/")
    return bool(path)


def extract_browser_snapshot(observation, browser_executor=None) -> "BrowserSnapshot":
    """
    Extract a BrowserSnapshot from an Observation or browser executor.
    
    Args:
        observation: Observation object with browser state
        browser_executor: Optional BrowserExecutor for richer DOM access
    
    Returns:
        BrowserSnapshot with structured browser state
    """
    snapshot = BrowserSnapshot(
        current_url=observation.url or "",
        title=observation.window_title or "",
        visible_text=observation.browser_visible_text or "",
    )
    
    # Extract links from clickables
    if observation.clickables:
        for clickable in observation.clickables:
            if clickable.get("type") == "link":
                link_data = {
                    "href": clickable.get("href", ""),
                    "text": clickable.get("text", ""),
                    "context": clickable.get("aria_label", ""),
                }
                snapshot.links.append(link_data)
    
    # Extract forms
    if observation.forms:
        snapshot.forms = observation.forms
    
    # If browser executor available, get richer DOM data
    if browser_executor:
        page = browser_executor.get_page()
        if page:
            try:
                # Get all links with more context
                links_data = page.evaluate("""() => {
                    const links = Array.from(document.querySelectorAll('a[href]'));
                    return links.slice(0, 100).map(link => ({
                        href: link.href,
                        text: link.textContent.trim().substring(0, 100),
                        context: link.getAttribute('aria-label') || link.title || '',
                        nav: link.closest('nav') !== null,
                        header: link.closest('header') !== null,
                    }));
                }""")
                
                if links_data:
                    snapshot.links = links_data
                
                # Get headings
                headings = page.evaluate("""() => {
                    const headings = Array.from(document.querySelectorAll('h1, h2, h3'));
                    return headings.slice(0, 10).map(h => h.textContent.trim());
                }""")
                
                if headings:
                    snapshot.headings = headings
                
                # Get nav elements
                nav_data = page.evaluate("""() => {
                    const navs = Array.from(document.querySelectorAll('nav a, [role="navigation"] a'));
                    return navs.slice(0, 30).map(link => ({
                        href: link.href,
                        text: link.textContent.trim().substring(0, 50),
                    }));
                }""")
                
                if nav_data:
                    snapshot.nav_elements = nav_data
                
            except Exception as exc:
                logger.warning("Failed to extract rich DOM data: %s", exc)
    
    return snapshot


class NavigationMode(Enum):
    """How to approach the navigation goal."""
    DIRECT_URL = "direct_url"
    SITE_SEARCH = "site_search"
    UI_NAVIGATION = "ui_navigation"
    UNRESOLVED = "unresolved"


class ConfidenceLevel(Enum):
    """Confidence in the resolved navigation."""
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class CandidateSource(Enum):
    """Where a candidate URL came from."""
    EXPLICIT = "explicit"
    OBSERVED_LINK = "observed_link"
    SITEMAP = "sitemap"
    LLM_RANKED = "llm_ranked"
    WEB_SEARCH = "web_search"
    HEURISTIC_GUESS = "heuristic_guess"


@dataclass
class NavigationCandidate:
    """A potential destination URL with evidence."""
    url: str
    source: CandidateSource
    score: float = 0.0
    visible_text: str = ""
    title: str = ""
    context: str = ""
    same_domain: bool = False
    recently_failed: bool = False
    evidence: Dict[str, Any] = field(default_factory=dict)


@dataclass
class NavigationResolution:
    """Result of navigation resolution."""
    mode: NavigationMode
    url: Optional[str] = None
    confidence: ConfidenceLevel = ConfidenceLevel.LOW
    source: Optional[CandidateSource] = None
    evidence: Dict[str, Any] = field(default_factory=dict)
    verification_hints: Dict[str, Any] = field(default_factory=dict)
    rejected_candidates: List[str] = field(default_factory=list)
    reasoning: str = ""


@dataclass
class BrowserSnapshot:
    """Structured browser state for navigation resolution."""
    current_url: str
    title: str = ""
    links: List[Dict[str, str]] = field(default_factory=list)
    forms: List[Dict[str, Any]] = field(default_factory=list)
    nav_elements: List[Dict[str, str]] = field(default_factory=list)
    headings: List[str] = field(default_factory=list)
    breadcrumbs: List[str] = field(default_factory=list)
    visible_text: str = ""


class NavigationResolver:
    """
    Resolves navigation intent to concrete URLs using grounded discovery.
    
    Uses a layered approach:
    1. Explicit URL extraction
    2. Playwright-based same-site discovery
    3. Candidate ranking (heuristic + optional LLM)
    4. Route decision (direct vs search vs UI)
    5. Verification planning
    """
    
    def __init__(self):
        self.session_memory: Dict[str, List[str]] = {}
    
    def resolve(
        self,
        destination_intent: str,
        phase_objective: str,
        task_goal: str,
        browser_snapshot: BrowserSnapshot,
        target_sites: Optional[List[str]] = None,
        step_history: Optional[List[Any]] = None,
    ) -> NavigationResolution:
        """
        Resolve navigation intent to a concrete action.
        
        Args:
            destination_intent: Semantic destination from planner
            phase_objective: Current phase objective
            task_goal: Overall task goal
            browser_snapshot: Current browser state
            target_sites: Known target domains
            step_history: Recent navigation attempts
        
        Returns:
            NavigationResolution with mode, URL, confidence, and evidence
        """
        logger.info("Resolving navigation: %s", destination_intent[:80])
        
        target_sites = target_sites or []
        step_history = step_history or []
        
        # Stage A: Check for explicit URL — only in destination_intent, not task_goal
        # (task_goal often contains the base domain e.g. "go to github.com", which
        # would cause the resolver to navigate back to the homepage on every step)
        explicit_url = self._extract_explicit_url(destination_intent, phase_objective)
        if explicit_url and _is_specific_url(explicit_url):
            logger.debug("Found explicit URL: %s", explicit_url)
            return NavigationResolution(
                mode=NavigationMode.DIRECT_URL,
                url=explicit_url,
                confidence=ConfidenceLevel.HIGH,
                source=CandidateSource.EXPLICIT,
                evidence={"explicit_url": explicit_url},
                verification_hints={"expected_url_pattern": explicit_url},
                reasoning="Explicit URL found in navigation intent",
            )
        
        # Stage B: Collect candidates from browser state
        candidates = self._collect_candidates(
            destination_intent,
            phase_objective,
            task_goal,
            browser_snapshot,
            target_sites,
            step_history,
        )
        
        if not candidates:
            logger.debug("No candidates found, checking if this is a search problem")
            return self._decide_fallback_mode(
                destination_intent,
                phase_objective,
                browser_snapshot,
            )
        
        # Stage C: Rank candidates
        ranked_candidates = self._rank_candidates(
            candidates,
            destination_intent,
            phase_objective,
            browser_snapshot,
        )
        
        # Stage D: Decide mode and select best candidate
        return self._decide_navigation_mode(
            ranked_candidates,
            destination_intent,
            phase_objective,
            browser_snapshot,
        )
    
    def verify_navigation(
        self,
        expected_resolution: NavigationResolution,
        actual_url: str,
        actual_title: str,
        actual_text: str,
    ) -> bool:
        """
        Verify that navigation succeeded.
        
        Args:
            expected_resolution: What we expected
            actual_url: Where we ended up
            actual_title: Page title
            actual_text: Visible page text
        
        Returns:
            True if navigation succeeded
        """
        if not expected_resolution.url:
            return False
        
        # Normalize URLs for comparison
        expected_normalized = self._normalize_url(expected_resolution.url)
        actual_normalized = self._normalize_url(actual_url)
        
        # Exact match
        if expected_normalized == actual_normalized:
            logger.debug("Navigation verified: exact URL match")
            return True
        
        # Same path with query params
        expected_parsed = urlparse(expected_normalized)
        actual_parsed = urlparse(actual_normalized)
        
        if (expected_parsed.netloc == actual_parsed.netloc and
            expected_parsed.path.rstrip('/') == actual_parsed.path.rstrip('/')):
            logger.debug("Navigation verified: same path")
            return True

        # Same root domain — accept SSO/SAML redirects (d2l.msu.edu → auth.msu.edu)
        def _root(netloc: str) -> str:
            parts = netloc.split(".")
            return ".".join(parts[-2:]) if len(parts) >= 2 else netloc

        if _root(expected_parsed.netloc) == _root(actual_parsed.netloc):
            logger.debug("Navigation verified: same root domain (SSO redirect)")
            return True

        # Check verification hints
        hints = expected_resolution.verification_hints
        
        if "expected_url_pattern" in hints:
            pattern = hints["expected_url_pattern"]
            if pattern in actual_url:
                logger.debug("Navigation verified: URL pattern match")
                return True
        
        if "expected_title_tokens" in hints:
            tokens = hints["expected_title_tokens"]
            if any(token.lower() in actual_title.lower() for token in tokens):
                logger.debug("Navigation verified: title token match")
                return True
        
        if "expected_text_tokens" in hints:
            tokens = hints["expected_text_tokens"]
            if any(token.lower() in actual_text.lower() for token in tokens):
                logger.debug("Navigation verified: text token match")
                return True
        
        logger.warning(
            "Navigation verification failed: expected %s, got %s",
            expected_normalized,
            actual_normalized,
        )
        return False
    
    def mark_failed(self, session_id: str, url: str):
        """Mark a URL as failed for this session to avoid retry loops."""
        if session_id not in self.session_memory:
            self.session_memory[session_id] = []
        self.session_memory[session_id].append(url)
        logger.debug("Marked %s as failed for session %s", url, session_id)
    
    def _extract_explicit_url(self, *texts: str) -> Optional[str]:
        """Extract explicit URL from text."""
        url_re = re.compile(
            r"(https?://[^\s'\"<>]+|www\.[^\s'\"<>]+|(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}(?:/[^\s'\"<>]*)?)",
            re.I,
        )
        
        for text in texts:
            for match in url_re.finditer(text or ""):
                candidate = match.group(1)
                normalized = self._normalize_url(candidate)
                if normalized:
                    return normalized
        
        return None
    
    def _normalize_url(self, url: str) -> Optional[str]:
        """Normalize a URL for comparison."""
        url = (url or "").strip().strip('"\'').rstrip("/")
        if not url:
            return None
        
        if url.startswith(("http://", "https://")):
            return url
        
        if url.startswith("www."):
            return f"https://{url}"
        
        if re.match(r"^(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}(?:/.*)?$", url, re.I):
            return f"https://{url}"
        
        return None
    
    def _collect_candidates(
        self,
        destination_intent: str,
        phase_objective: str,
        task_goal: str,
        browser_snapshot: BrowserSnapshot,
        target_sites: List[str],
        step_history: List[Any],
    ) -> List[NavigationCandidate]:
        """Collect candidate URLs from browser state."""
        candidates = []
        current_domain = self._get_domain(browser_snapshot.current_url)
        
        # Collect from observed links
        for link in browser_snapshot.links:
            href = link.get("href", "")
            if not href or href.startswith(("#", "javascript:", "mailto:")):
                continue
            
            # Make absolute
            absolute_url = urljoin(browser_snapshot.current_url, href)
            normalized = self._normalize_url(absolute_url)
            if not normalized:
                continue
            
            # Check if same domain
            link_domain = self._get_domain(normalized)
            same_domain = link_domain == current_domain
            
            # Check if recently failed
            recently_failed = self._was_recently_failed(normalized, step_history)
            
            candidate = NavigationCandidate(
                url=normalized,
                source=CandidateSource.OBSERVED_LINK,
                visible_text=link.get("text", ""),
                context=link.get("context", ""),
                same_domain=same_domain,
                recently_failed=recently_failed,
                evidence={"link_data": link},
            )
            
            candidates.append(candidate)
        
        # Collect from forms (search endpoints)
        for form in browser_snapshot.forms:
            action = form.get("action", "")
            if action:
                absolute_url = urljoin(browser_snapshot.current_url, action)
                normalized = self._normalize_url(absolute_url)
                if normalized:
                    candidate = NavigationCandidate(
                        url=normalized,
                        source=CandidateSource.OBSERVED_LINK,
                        visible_text=f"Search form: {form.get('placeholder', '')}",
                        same_domain=self._get_domain(normalized) == current_domain,
                        evidence={"form_data": form},
                    )
                    candidates.append(candidate)
        
        logger.debug("Collected %d candidates from browser state", len(candidates))
        return candidates
    
    def _rank_candidates(
        self,
        candidates: List[NavigationCandidate],
        destination_intent: str,
        phase_objective: str,
        browser_snapshot: BrowserSnapshot,
    ) -> List[NavigationCandidate]:
        """Rank candidates by relevance."""
        intent_lower = destination_intent.lower()
        objective_lower = phase_objective.lower()
        
        for candidate in candidates:
            score = 0.0
            
            # Same domain bonus
            if candidate.same_domain:
                score += 10.0
            
            # Recently failed penalty
            if candidate.recently_failed:
                score -= 50.0
            
            # Text overlap with intent
            text_lower = candidate.visible_text.lower()
            intent_tokens = set(re.findall(r'\w+', intent_lower))
            text_tokens = set(re.findall(r'\w+', text_lower))
            overlap = len(intent_tokens & text_tokens)
            score += overlap * 5.0
            
            # URL path token overlap
            path = urlparse(candidate.url).path
            path_tokens = set(re.findall(r'\w+', path.lower()))
            path_overlap = len(intent_tokens & path_tokens)
            score += path_overlap * 3.0
            
            # Objective overlap
            objective_tokens = set(re.findall(r'\w+', objective_lower))
            objective_overlap = len(objective_tokens & text_tokens)
            score += objective_overlap * 2.0
            
            candidate.score = score
        
        # Sort by score descending
        ranked = sorted(candidates, key=lambda c: c.score, reverse=True)
        
        logger.debug(
            "Ranked %d candidates, top score: %.1f",
            len(ranked),
            ranked[0].score if ranked else 0.0,
        )
        
        return ranked
    
    def _decide_navigation_mode(
        self,
        candidates: List[NavigationCandidate],
        destination_intent: str,
        phase_objective: str,
        browser_snapshot: BrowserSnapshot,
    ) -> NavigationResolution:
        """Decide whether to use direct URL, site search, or UI navigation."""
        if not candidates:
            return self._decide_fallback_mode(destination_intent, phase_objective, browser_snapshot)
        
        best = candidates[0]
        
        # High confidence threshold
        if best.score >= 15.0 and best.same_domain and not best.recently_failed:
            return NavigationResolution(
                mode=NavigationMode.DIRECT_URL,
                url=best.url,
                confidence=ConfidenceLevel.HIGH,
                source=best.source,
                evidence={"candidate": best, "score": best.score},
                verification_hints={
                    "expected_url_pattern": urlparse(best.url).path,
                    "expected_text_tokens": re.findall(r'\w+', best.visible_text),
                },
                reasoning=f"High-scoring same-domain link: {best.visible_text[:50]}",
            )
        
        # Medium confidence threshold
        if best.score >= 8.0 and best.same_domain:
            return NavigationResolution(
                mode=NavigationMode.DIRECT_URL,
                url=best.url,
                confidence=ConfidenceLevel.MEDIUM,
                source=best.source,
                evidence={"candidate": best, "score": best.score},
                verification_hints={
                    "expected_url_pattern": urlparse(best.url).path,
                },
                reasoning=f"Medium-scoring same-domain link: {best.visible_text[:50]}",
            )
        
        # Low confidence - check if this is a search problem
        return self._decide_fallback_mode(destination_intent, phase_objective, browser_snapshot)
    
    def _decide_fallback_mode(
        self,
        destination_intent: str,
        phase_objective: str,
        browser_snapshot: BrowserSnapshot,
    ) -> NavigationResolution:
        """Decide fallback mode when no good URL candidate exists."""
        intent_lower = destination_intent.lower()
        
        # Check for search indicators
        search_indicators = ["find", "search", "look for", "look up", "discover"]
        if any(indicator in intent_lower for indicator in search_indicators):
            # Check if a search form is available
            if browser_snapshot.forms:
                return NavigationResolution(
                    mode=NavigationMode.SITE_SEARCH,
                    confidence=ConfidenceLevel.MEDIUM,
                    evidence={"forms": browser_snapshot.forms},
                    reasoning="Search intent detected and search form available",
                )
        
        # Check for UI navigation indicators
        ui_indicators = ["open", "click", "select", "go to", "navigate to"]
        if any(indicator in intent_lower for indicator in ui_indicators):
            return NavigationResolution(
                mode=NavigationMode.UI_NAVIGATION,
                confidence=ConfidenceLevel.LOW,
                reasoning="UI navigation intent detected, no direct URL found",
            )
        
        # Unresolved
        return NavigationResolution(
            mode=NavigationMode.UNRESOLVED,
            confidence=ConfidenceLevel.LOW,
            reasoning="Could not resolve to direct URL, search, or UI navigation",
        )
    
    def _get_domain(self, url: str) -> str:
        """Extract domain from URL."""
        parsed = urlparse(url)
        return parsed.netloc.lower()
    
    def _was_recently_failed(self, url: str, step_history: List[Any], session_id: str = "") -> bool:
        """Check if this URL was recently attempted and failed."""
        normalized = self._normalize_url(url)
        if not normalized:
            return False

        # Check session_memory (populated by mark_failed)
        if session_id and normalized in (self._normalize_url(u) or "" for u in self.session_memory.get(session_id, [])):
            return True

        for step in step_history[-3:]:
            if hasattr(step, 'action') and step.action == 'navigate':
                if hasattr(step, 'target') and self._normalize_url(step.target) == normalized:
                    if hasattr(step, 'ok') and not step.ok:
                        return True

        return False
