"""
Task executor — main plan → act → observe → repeat loop.

Integrates planner, policy, observer, executor, and controller into
a working autonomous task execution system.
"""

import logging
import re
import time
from typing import Optional, Tuple, Dict, Any
from urllib.parse import urlparse

from autonomy.task_models import (
    TaskSession,
    TaskStatus,
    TaskStep,
    TaskPhase,
    BackendType,
    RiskLevel,
)
from autonomy.task_planner import plan_task_phases, plan_next_step, reflect_on_failure
from autonomy.task_policy import requires_approval, should_pause_for_blocked_state
from autonomy.task_controller import TaskController
from autonomy.observer import observe_browser_state, observe_native_app_state, Observation
from autonomy.observation_cache import cache_observation, get_cached_observation, invalidate_cache
from autonomy.browser_backends import select_backend_for_task, execute_browser_action, get_browser_state, BrowserBackend
from autonomy.browser_executor import BrowserExecutor
from autonomy.navigation_resolver import NavigationResolver, NavigationMode, extract_browser_snapshot
from autonomy.action_verifier import (
    LoopDetector,
    ActionSignature,
    compute_page_fingerprint,
    verify_action_effect,
)

logger = logging.getLogger("iris.autonomy.executor")


class TaskExecutor:
    """
    Main autonomous task executor.
    
    Runs the plan → act → observe → repeat loop until task completes,
    fails, or requires user intervention.
    """
    
    def __init__(self, controller: TaskController):
        """
        Initialize task executor.
        
        Args:
            controller: TaskController instance
        """
        self.controller = controller
        self.browser_executor: Optional[BrowserExecutor] = None
        self.current_backend: Optional[BrowserBackend] = None
        self.navigation_resolver = NavigationResolver()
        self.loop_detector = LoopDetector(max_attempts=3)
        self._auth_completed: set = set()  # netlocs where auth already succeeded this task
    
    def execute_task(
        self,
        session: TaskSession,
        max_iterations: int = 50,
    ) -> Tuple[TaskStatus, str]:
        """
        Execute a task session until completion or interruption.
        
        Args:
            session: Task session to execute
            max_iterations: Maximum iterations (safety limit)
        
        Returns:
            (final_status, message)
        """
        logger.info(
            "Starting task execution: %s (timeout: %.0fs, max_steps: %d)",
            session.goal,
            session.timeout_seconds,
            session.max_steps,
        )
        
        try:
            # Generate macro plan if not already done
            if not session.plan:
                logger.info("Generating task plan...")
                session.plan = plan_task_phases(
                    session.goal,
                    session.target_sites,
                    session.target_apps,
                )
                self.controller.checkpoint(
                    session,
                    "planning",
                    None,
                    "Generated task plan",
                    TaskStatus.RUNNING,
                    f"Created {len(session.plan.phases)} phases",
                )
            
            # Select backend
            self.current_backend = select_backend_for_task(
                session.target_sites,
                session.target_apps,
            )
            logger.info("Selected backend: %s", self.current_backend.value)
            
            # Initialize browser executor if needed
            if self.current_backend == BrowserBackend.PLAYWRIGHT:
                self.browser_executor = BrowserExecutor(headless=False)
                # Verify the page is actually alive (get_page restarts session if dead)
                page = self.browser_executor.get_page()
                if not page:
                    return TaskStatus.FAILED, "Could not start browser session"
            
            # Main execution loop
            session.status = TaskStatus.RUNNING
            session.started_at = time.time()
            
            iteration = 0
            while iteration < max_iterations:
                iteration += 1
                
                # Check timeout
                if self.controller.check_timeout(session):
                    return TaskStatus.TIMEOUT, "Task timed out"
                
                # Check step budget
                if self.controller.check_step_budget(session):
                    return TaskStatus.FAILED, "Step budget exhausted"
                
                # Get current phase
                current_phase = session.plan.current_phase()
                if not current_phase:
                    # All phases complete
                    self.controller.complete_task(session, True, "All phases completed successfully")
                    return TaskStatus.COMPLETE, "Task completed successfully"
                
                # Check if phase is already complete
                if current_phase.completed:
                    if session.plan.advance_phase():
                        logger.info("Advanced to next phase")
                        continue
                    else:
                        # No more phases
                        self.controller.complete_task(session, True, "All phases completed")
                        return TaskStatus.COMPLETE, "Task completed"
                
                # Mark phase as started
                if not current_phase.started_at:
                    current_phase.started_at = time.time()
                    logger.info("Starting phase: %s", current_phase.objective)
                
                # Observe current state
                observation = self._observe_current_state(session)

                # Check for login page on every iteration — catches JS redirects
                # like d2l.msu.edu/loginh → auth.msu.edu that don't trigger a
                # Playwright navigate action and would otherwise be missed.
                if self.browser_executor and observation and observation.url:
                    self._maybe_auto_login(session)
                    self._sweep_popups()
                    # _maybe_auto_login may have auto-completed the current phase
                    # (e.g. "already logged in" → credential phase marked done).
                    # Re-iterate so we pick up the next phase instead of trying
                    # to plan a step for a phase that is already complete.
                    if current_phase.completed:
                        continue

                # Check for blocked states
                if observation.blocked_state:
                    blocked_type = observation.blocked_state
                    logger.warning("Blocked state detected: %s", blocked_type)
                    
                    # Map to appropriate status
                    if blocked_type == "2fa_required":
                        session.status = TaskStatus.PAUSED_2FA
                    elif blocked_type == "captcha_required":
                        session.status = TaskStatus.PAUSED_CAPTCHA
                    elif blocked_type == "permission_required":
                        session.status = TaskStatus.PAUSED_PERMISSION
                    else:
                        session.status = TaskStatus.PAUSED_INPUT
                    
                    session.blocker_message = f"Blocked: {blocked_type}"
                    self.controller.checkpoint(
                        session,
                        current_phase.phase_id,
                        None,
                        observation.to_summary(include_vision=False),
                        session.status,
                        f"Paused: {blocked_type}",
                    )
                    return session.status, session.blocker_message
                
                # Plan next step
                step = self._plan_next_step(session, current_phase, observation)
                
                if not step:
                    # Planning failed, mark phase as failed
                    current_phase.error = "Failed to plan next step"
                    logger.error("Step planning failed for phase: %s", current_phase.objective)
                    
                    # Try to advance to next phase
                    if session.plan.advance_phase():
                        continue
                    else:
                        self.controller.complete_task(session, False, "Planning failed")
                        return TaskStatus.FAILED, "Failed to plan next step"
                
                # Resolve navigation if this is a navigate step
                if step.action == "navigate":
                    step = self._resolve_navigation(session, current_phase, step, observation)
                    if not step:
                        # Resolution failed, try next iteration
                        logger.warning("Navigation resolution failed, continuing to next iteration")
                        time.sleep(0.25)
                        continue
                
                # Check if phase is done
                if step.action == "done":
                    current_phase.completed = True
                    current_phase.completed_at = time.time()
                    logger.info("Phase completed: %s", current_phase.objective)
                    
                    self.controller.checkpoint(
                        session,
                        current_phase.phase_id,
                        step.step_id,
                        observation.to_summary(include_vision=False),
                        TaskStatus.RUNNING,
                        f"Phase '{current_phase.objective}' complete",
                    )
                    
                    # Advance to next phase
                    if not session.plan.advance_phase():
                        # No more phases, task complete
                        self.controller.complete_task(session, True, "All phases completed")
                        return TaskStatus.COMPLETE, "Task completed successfully"
                    
                    continue
                
                # Check if approval required
                if requires_approval(step):
                    logger.info("Step requires approval: %s", step.action)
                    approval = self.controller.pause_for_approval(
                        session,
                        f"{step.action} '{step.target}'",
                        step.risk_level,
                        step.context,
                    )
                    return TaskStatus.PAUSED_APPROVAL, f"Approval required: {approval.action_description}"
                
                # Execute step
                result = self._execute_step(session, step, current_phase)
                
                # Record step
                session.steps.append(step)
                session.current_step_count += 1
                
                # Checkpoint after step
                self.controller.checkpoint(
                    session,
                    current_phase.phase_id,
                    step.step_id,
                    observation.to_summary(include_vision=False),
                    TaskStatus.RUNNING,
                    f"Executed: {step.action} '{step.target}' → {'OK' if step.ok else 'FAILED'}",
                )
                
                # If step failed, reflect and try a different approach
                if not step.ok:
                    logger.warning("Step failed: %s", step.error)

                    if step.retry_count == 0:
                        # First failure — ask LLM to reason about a different approach
                        obs_summary = observation.to_summary(include_vision=False) if observation else ""
                        phase_steps = [s for s in session.steps if s.phase_id == current_phase.phase_id]
                        recovery_step = reflect_on_failure(
                            step,
                            step.error or "unknown error",
                            obs_summary,
                            current_phase,
                            session.goal,
                            step_history=phase_steps,
                        )
                        if recovery_step:
                            logger.info("Reflection proposed alternative: %s '%s'", recovery_step.action, recovery_step.target)
                            # Execute the recovery step immediately
                            recovery_result = self._execute_step(session, recovery_step, current_phase)
                            session.steps.append(recovery_step)
                            session.current_step_count += 1
                            if recovery_step.ok:
                                logger.info("Recovery step succeeded")
                                time.sleep(0.5)
                                continue
                            logger.warning("Recovery step also failed: %s", recovery_step.error)
                        else:
                            # Reflection returned None (parse failure or same action) — fall back
                            # to a cheap, rule-based recovery step to avoid burning more quota.
                            rule_step = self._rule_based_recovery(step, current_phase)
                            if rule_step:
                                logger.info(
                                    "Rule-based recovery: %s '%s' (reflection unavailable)",
                                    rule_step.action, rule_step.target,
                                )
                                rule_result = self._execute_step(session, rule_step, current_phase)
                                session.steps.append(rule_step)
                                session.current_step_count += 1
                                if rule_step.ok:
                                    logger.info("Rule-based recovery step succeeded")
                                    time.sleep(0.5)
                                    continue
                                logger.warning("Rule-based recovery step also failed: %s", rule_step.error)

                    step.retry_count += 1
                    if step.retry_count >= 2:
                        logger.error("Step failed after reflection + retry, marking phase as failed")
                        current_phase.error = step.error
                        if session.plan.advance_phase():
                            continue
                        else:
                            self.controller.complete_task(session, False, f"Step failed: {step.error}")
                            return TaskStatus.FAILED, f"Step failed: {step.error}"
                
                # Invalidate observation cache so the next iteration always sees fresh
                # browser state — stale observations from mid-navigation redirects
                # are a primary driver of hallucinated selectors.
                invalidate_cache(session.session_id)

                # Small delay between steps
                time.sleep(0.5)
            
            # Max iterations reached
            logger.warning("Max iterations reached: %d", max_iterations)
            self.controller.complete_task(session, False, "Max iterations reached")
            return TaskStatus.FAILED, "Max iterations reached"
        
        except Exception as exc:
            logger.error("Task execution error: %s", exc, exc_info=True)
            session.error_message = str(exc)
            self.controller.complete_task(session, False, f"Execution error: {exc}")
            return TaskStatus.FAILED, f"Error: {exc}"
        
        finally:
            # Cleanup
            invalidate_cache(session.session_id)

    def _rule_based_recovery(self, failed_step: TaskStep, phase: TaskPhase) -> Optional[TaskStep]:
        """
        Return a cheap, deterministic recovery step when LLM reflection fails.

        Rules (by failed action type):
        - click  → extract forms to re-observe page structure
        - fill   → extract forms to re-observe inputs
        - navigate → extract url to confirm current location
        - other  → wait load to let the page settle
        """
        action = failed_step.action
        step_id = f"step_fallback_{failed_step.step_id}"

        if action in ("click", "fill"):
            target = "forms"
            reason = f"{action}_failed_re_observe_forms"
        elif action == "navigate":
            target = "url"
            reason = "navigate_failed_re_observe_url"
        else:
            target = "load"
            reason = f"{action}_failed_settle"

        recover_action = "extract" if action != "wait" and target in ("forms", "url", "text", "links", "all") else "wait"
        return TaskStep(
            step_id=step_id,
            phase_id=phase.phase_id,
            action=recover_action,
            target=target,
            context={"reason": reason},
            backend=phase.backend,
            risk_level=RiskLevel.SAFE,
            requires_approval=False,
        )

    def _observe_current_state(self, session: TaskSession) -> Observation:
        """
        Observe current state with caching.
        
        Args:
            session: Task session
        
        Returns:
            Observation object
        """
        # Check cache first
        cached = get_cached_observation(session.session_id, max_age_seconds=3.0)
        if cached:
            logger.debug("Using cached observation")
            return cached
        
        # Create new observation
        if self.current_backend == BrowserBackend.PLAYWRIGHT and self.browser_executor:
            observation = observe_browser_state(self.browser_executor, use_vision=False)
        elif session.target_apps:
            observation = observe_native_app_state(session.target_apps[0], use_vision=False)
        else:
            # Fallback: create basic observation
            from autonomy.observer import Observation, SurfaceType
            observation = Observation(surface_type=SurfaceType.UNKNOWN)
        
        # Cache observation
        cache_observation(session.session_id, observation)
        
        return observation

    def _plan_next_step(
        self,
        session: TaskSession,
        phase,
        observation: Observation,
    ) -> Optional[TaskStep]:
        """
        Plan the next step within a phase.
        
        Args:
            session: Task session
            phase: Current phase
            observation: Current observation
        
        Returns:
            TaskStep or None
        """
        # Get recent steps for this phase
        phase_steps = [s for s in session.steps if s.phase_id == phase.phase_id]
        
        # Generate observation summary
        obs_summary = observation.to_summary(include_vision=False)
        
        # Plan next step
        step = plan_next_step(
            phase,
            obs_summary,
            phase_steps,
            task_goal=session.goal,
            target_sites=session.target_sites,
        )
        
        return step

    def _extract_bootstrap_url(self, session: TaskSession, step: TaskStep) -> Optional[str]:
        """
        Extract a base domain URL to bootstrap navigation when the browser is blank.
        Priority: target_sites > goal > step target.
        """
        # 1. Explicit target sites
        for site in (session.target_sites or []):
            if site and "." in site:
                url = site if site.startswith("http") else f"https://{site}"
                parsed = urlparse(url)
                return f"{parsed.scheme}://{parsed.netloc}"

        # 2. Parse a domain from task_goal or step target
        _domain_re = re.compile(
            r'\b((?:https?://)?(?:www\.)?[\w-]+\.(?:com|org|net|io|edu|gov|co|app|dev|ai))(?:/\S*)?\b',
            re.I,
        )
        for text in (step.target or "", session.goal or ""):
            m = _domain_re.search(text)
            if m:
                raw = m.group(1)
                url = raw if raw.startswith("http") else f"https://{raw}"
                parsed = urlparse(url)
                return f"{parsed.scheme}://{parsed.netloc}"

        return None

    def _resolve_navigation(
        self,
        session: TaskSession,
        phase,
        step: TaskStep,
        observation: Observation,
    ) -> Optional[TaskStep]:
        """
        Resolve a navigate step using the NavigationResolver.
        
        Args:
            session: Task session
            phase: Current phase
            step: Navigate step to resolve
            observation: Current observation
        
        Returns:
            Resolved step or None if resolution failed
        """
        # Extract browser snapshot
        browser_snapshot = extract_browser_snapshot(observation, self.browser_executor)

        # Get phase steps for history
        phase_steps = [s for s in session.steps if s.phase_id == phase.phase_id]

        base_url = self._extract_bootstrap_url(session, step)
        current_url = (browser_snapshot.current_url or "").strip()
        current_domain = urlparse(current_url).netloc.lower()
        bootstrap_domain = urlparse(base_url).netloc.lower() if base_url else ""
        has_started_navigation = any(s.action == "navigate" for s in session.steps)
        bootstrap_url_schemes = (
            "about:",
            "data:",
            "chrome://",
            "chrome-error://",
            "edge://",
            "file://",
        )
        needs_bootstrap = bool(
            base_url and (
                not current_url
                or current_url in ("about:blank", "")
                or current_url.startswith(bootstrap_url_schemes)
                or (
                    not has_started_navigation
                    and bootstrap_domain
                    and current_domain
                    and current_domain != bootstrap_domain
                )
            )
        )
        if needs_bootstrap:
            logger.info("Bootstrapping navigation to base URL: %s", base_url)
            step.target = base_url
            step.context["bootstrap_navigation"] = True
            return step
        
        # Resolve navigation
        resolution = self.navigation_resolver.resolve(
            destination_intent=step.target,
            phase_objective=phase.objective,
            task_goal=session.goal,
            browser_snapshot=browser_snapshot,
            target_sites=session.target_sites,
            step_history=phase_steps,
        )
        
        logger.info(
            "Navigation resolved: mode=%s, confidence=%s, url=%s",
            resolution.mode.value,
            resolution.confidence.value,
            resolution.url or "none",
        )
        
        # Handle different resolution modes
        if resolution.mode == NavigationMode.DIRECT_URL and resolution.url:
            # Update step with resolved URL
            step.target = resolution.url
            step.context["resolution"] = {
                "mode": resolution.mode.value,
                "confidence": resolution.confidence.value,
                "source": resolution.source.value if resolution.source else None,
                "reasoning": resolution.reasoning,
            }
            step.context["verification_hints"] = resolution.verification_hints
            return step
        
        elif resolution.mode == NavigationMode.SITE_SEARCH:
            # Convert to a site search action
            logger.info("Converting to site search action")
            # For now, let the planner handle this in the next iteration
            # TODO: Could synthesize a search step here
            return None
        
        elif resolution.mode == NavigationMode.UI_NAVIGATION:
            # Let the planner handle UI navigation
            logger.info("Deferring to UI navigation via planner")
            return None
        
        else:
            # Unresolved
            logger.warning("Navigation could not be resolved: %s", resolution.reasoning)
            return None

    def _capture_browser_state(self) -> Optional[Dict[str, Any]]:
        """
        Capture current browser state for verification.
        
        Returns:
            Dict with url, title, visible_text, fingerprint or None
        """
        if not self.browser_executor:
            return None
        
        page = self.browser_executor.get_page()
        if not page:
            return None
        
        try:
            url = page.url
            title = page.title()
            visible_text = page.evaluate("() => document.body.innerText || ''")[:500]
            
            fingerprint = compute_page_fingerprint(url, title, visible_text)
            
            return {
                "url": url,
                "title": title,
                "visible_text": visible_text,
                "fingerprint": fingerprint,
            }
        except Exception as exc:
            logger.warning("Failed to capture browser state: %s", exc)
            return None
    
    def _verify_navigation(self, step: TaskStep, result: Dict[str, Any]) -> bool:
        """
        Verify that navigation succeeded as expected.
        
        Args:
            step: The navigate step that was executed
            result: Execution result
        
        Returns:
            True if verification passed
        """
        if not self.browser_executor:
            # Can't verify without browser executor
            return True
        
        page = self.browser_executor.get_page()
        if not page:
            return True
        
        try:
            actual_url = page.url
            actual_title = page.title()
            actual_text = page.inner_text("body")[:500] if page.query_selector("body") else ""
        except Exception as exc:
            logger.warning("Failed to get page state for verification: %s", exc)
            return True  # Don't fail on verification errors
        
        # Build expected resolution from step context
        from autonomy.navigation_resolver import NavigationResolution, NavigationMode, ConfidenceLevel
        
        resolution_data = step.context.get("resolution", {})
        verification_hints = step.context.get("verification_hints", {})
        
        expected_resolution = NavigationResolution(
            mode=NavigationMode.DIRECT_URL,
            url=step.target,
            confidence=ConfidenceLevel.HIGH,
            verification_hints=verification_hints,
        )
        
        # Verify using the resolver
        return self.navigation_resolver.verify_navigation(
            expected_resolution,
            actual_url,
            actual_title,
            actual_text,
        )

    def _execute_step(self, session: TaskSession, step: TaskStep, phase: TaskPhase) -> Dict[str, Any]:
        """
        Execute a single step with effect verification and loop detection.
        
        Args:
            session: Task session
            step: Step to execute
            phase: Current phase
        
        Returns:
            Execution result dict
        """
        logger.info("Executing step: %s '%s'", step.action, step.target)

        # Hard guard — never click logout/signout during autonomous tasks.
        # Seeing these elements is a completion signal, not an action target.
        _DESTRUCTIVE_FALLBACKS = {"log out", "sign out", "logout", "signout"}
        if step.action == "click":
            fb = (step.context.get("fallback_text") or "").lower()
            tgt = (step.target or "").lower()
            if fb in _DESTRUCTIVE_FALLBACKS or any(d in tgt for d in _DESTRUCTIVE_FALLBACKS):
                logger.warning("Blocked destructive click target '%s' — treating phase as done", step.target)
                step.ok = False
                step.error = "Blocked: clicking Log Out / Sign Out is not allowed during autonomous tasks"
                return {"ok": False, "error": step.error}

        step.executed = True
        step.executed_at = time.time()

        try:
            # Capture before state
            before_state = self._capture_browser_state()
            
            # Check loop detector BEFORE execution
            if before_state:
                signature = ActionSignature(
                    action=step.action,
                    target=step.target,
                    page_url=before_state.get("url", ""),
                    page_fingerprint=before_state.get("fingerprint", ""),
                    phase_objective=phase.objective,
                )
                
                should_break, reason = self.loop_detector.should_break_loop(signature)
                if should_break:
                    logger.error("Loop breaker triggered: %s", reason)
                    step.ok = False
                    step.error = f"Loop detected: {reason}"
                    return {"ok": False, "error": step.error}
            
            # Execute via backend
            result = execute_browser_action(
                self.current_backend,
                step.action,
                step.target,
                step.context,
            )
            invalidate_cache(session.session_id)
            
            step.ok = result.get("ok", False)
            step.result = result.get("result") or result.get("url")
            step.error = result.get("error")
            
            # Capture after state
            after_state = self._capture_browser_state()
            
            # Verify action had expected effect
            if step.ok and before_state and after_state:
                verified, verify_error = verify_action_effect(
                    step.action,
                    step.target,
                    before_state,
                    after_state,
                    result,
                )
                
                if not verified:
                    logger.warning("Action effect verification failed: %s", verify_error)
                    step.ok = False
                    step.error = f"Verification failed: {verify_error}"
                    result["ok"] = False
                    result["error"] = step.error
            
            # Record attempt in loop detector
            if before_state:
                self.loop_detector.record_attempt(signature, step.ok)
            
            # Auto-login: check for login page after every navigate
            if step.ok and step.action == "navigate":
                self._maybe_auto_login(session)

            # Special handling for navigation verification
            if step.ok and step.action == "navigate" and "resolution" in step.context:
                verified = self._verify_navigation(step, result)
                if not verified:
                    logger.warning("Navigation verification failed")
                    step.ok = False
                    step.error = "Navigation verification failed"
                    # Mark this URL as failed to avoid retry loops
                    self.navigation_resolver.mark_failed(session.session_id, step.target)
            
            if step.ok:
                logger.info("Step succeeded: %s", step.result)
            else:
                logger.warning("Step failed: %s", step.error)
            
            return result
        
        except Exception as exc:
            logger.error("Step execution error: %s", exc)
            step.ok = False
            step.error = str(exc)
            return {"ok": False, "error": str(exc)}

    def _maybe_auto_login(self, session) -> None:
        """
        Check if the current page needs authentication and run AuthController if so.

        Handles two cases:
        1. Page IS a login form  → run AuthController.run() synchronously
        2. Page has a Login CTA  → click it so the browser reaches the login form,
           then AuthController will handle the form on the next iteration
        """
        try:
            from autonomy.login_detector import is_login_page
            from autonomy.auth_controller import AuthController
            from autonomy.auto_login import _credential_lookup_keys
            from autonomy.credential_vault import get_credential

            if not self.browser_executor:
                return
            page = self.browser_executor.get_page()
            if not page:
                return

            url    = page.url
            netloc = urlparse(url).netloc.lower() or url

            # Skip sites where auth already completed this task
            if netloc in self._auth_completed:
                return

            title = ""
            text  = ""
            try:
                title = page.title()
                text  = page.evaluate("() => document.body.innerText || ''")[:1000]
            except Exception:
                pass

            # Compute credential availability once — used by both branches below.
            has_creds = any(get_credential(k) for k in _credential_lookup_keys(url))

            if not is_login_page(url, title, text):
                # Not a login form.
                # Only manage auth for domains where we have stored credentials;
                # ignore unrelated sites entirely.
                if not has_creds:
                    return

                # Check for a visible Login CTA button.
                _CTA = [
                    'a:has-text("Log In")',
                    'a:has-text("Log in")',
                    'a:has-text("Sign in")',
                    'a:has-text("Sign In")',
                    'button:has-text("Log In")',
                    'button:has-text("Log in")',
                    'button:has-text("Sign in")',
                    'button:has-text("Sign In")',
                ]
                cta_found = False
                for sel in _CTA:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0 and loc.first.is_visible():
                            logger.info("Login CTA found at %s — clicking", url)
                            loc.first.click(timeout=5000)
                            try:
                                page.wait_for_load_state("domcontentloaded", timeout=10000)
                            except Exception:
                                pass
                            cta_found = True
                            break
                    except Exception:
                        continue

                if not cta_found:
                    # No login form AND no visible Login CTA on a credentialed domain →
                    # the browser session is already authenticated.
                    # Auto-complete any pending credential phase so the planner
                    # doesn't generate "Enter credentials" steps for a logged-in page.
                    phase = session.plan.current_phase() if session.plan else None
                    if phase and not phase.completed and phase.requires_credentials:
                        logger.info(
                            "Already logged in at %s (no login form/CTA found) — "
                            "auto-completing credential phase '%s'",
                            url, phase.objective,
                        )
                        phase.completed = True
                        import time as _t2
                        phase.completed_at = _t2.time()
                        session.plan.advance_phase()
                return

            # This is a login form.
            # Don't attempt auth if we have no credentials — leave it to the user.
            if not has_creds:
                return

            # Hand off to AuthController
            logger.info("Login page detected at %s — running AuthController", url)

            dest = self._resolve_destination(session)
            controller = AuthController()
            result = controller.run(page, url, destination=dest)

            if result.success:
                logger.info("AuthController: %s", result.message)
                # Mark root domain as done so we don't re-trigger on the same session
                from urllib.parse import urlparse as _up
                root = ".".join(_up(url).netloc.split(".")[-2:])
                self._auth_completed.add(root)
                self._auth_completed.add(netloc)
                # Advance any current phase that was purely about authentication
                # so the planner doesn't keep poking at the now-logged-in page
                if session.plan:
                    phase = session.plan.current_phase()
                    if phase and not phase.completed and phase.requires_credentials:
                        logger.info("AuthController: marking credential phase '%s' complete", phase.objective)
                        phase.completed = True
                        import time as _t
                        phase.completed_at = _t.time()
                        session.plan.advance_phase()

            elif result.message.startswith("no_credentials:"):
                domain = result.message.split(":", 1)[1]
                logger.info("No credentials for %s — continuing without login", domain)

            elif result.state.value == "blocked_mfa":
                logger.info("AuthController: MFA required — pausing for user")
                # The main loop will pick up the BLOCKED_MFA state next iteration
                session.status_hint = "blocked_mfa"

            else:
                logger.warning("AuthController failed: %s", result.message)

        except Exception as exc:
            logger.warning("_maybe_auto_login error: %s", exc)

    def _sweep_popups(self) -> None:
        """Silently dismiss any post-login popups before the planner runs."""
        if not self.browser_executor:
            return
        try:
            page = self.browser_executor.get_page()
            if not page:
                return
            from autonomy.auth_controller import AuthController
            AuthController()._dismiss_popups(page, wait_seconds=0.0)
        except Exception:
            pass

    def _resolve_destination(self, session) -> Optional[str]:
        """Return the intended post-login destination URL for the current session."""
        try:
            from autonomy.task_planner import _SITE_HINT_BASE_URLS
            if hasattr(session, "target_sites") and session.target_sites:
                return session.target_sites[0]
            if hasattr(session, "goal") and session.goal:
                goal_lower = session.goal.lower()
                for hint, hint_url in sorted(
                    _SITE_HINT_BASE_URLS.items(), key=lambda kv: len(kv[0]), reverse=True
                ):
                    if hint in goal_lower:
                        return hint_url
        except Exception:
            pass
        return None
