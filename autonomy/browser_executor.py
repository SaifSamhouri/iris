"""
Browser executor — normalized actions for Playwright-based web automation.

Provides high-level browser actions: navigate, click, fill, wait, extract, submit.
"""

import logging
import time
from typing import Any, Dict, Optional, List
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from autonomy.playwright_session import PlaywrightSession, start_global_session, get_global_session

logger = logging.getLogger("iris.autonomy.browser_executor")


class BrowserExecutor:
    """
    High-level browser automation executor using Playwright.
    
    Provides a clean interface for autonomous web tasks.
    """
    
    def __init__(self, session: Optional[PlaywrightSession] = None, headless: bool = False):
        """
        Initialize browser executor.
        
        Args:
            session: Existing PlaywrightSession or None to create one
            headless: Run in headless mode (default False for visibility)
        """
        if session:
            self.session = session
        else:
            self.session = start_global_session(headless=headless)
        
        self.last_action_time = time.time()
        self.last_interactive_elements: List[dict] = []
    
    def get_page(self) -> Optional[Page]:
        """Get the active Playwright page, recovering if the session died mid-task."""
        page = self.session.get_page()
        if page is None or not self.session.is_active():
            # Session died — restart and get a new page
            logger.warning("Browser page is dead, restarting session")
            try:
                self.session.cleanup()
            except Exception:
                pass
            self.session = start_global_session(headless=self.session.headless)
            page = self.session.get_page()
        return page
    
    def navigate(self, url: str, wait_until: str = "domcontentloaded") -> Dict[str, Any]:
        """
        Navigate to a URL.
        
        Args:
            url: Target URL
            wait_until: Wait condition (load, domcontentloaded, networkidle)
        
        Returns:
            Result dict with ok, url, title
        """
        page = self.get_page()
        if not page:
            return {"ok": False, "error": "No active page"}
        
        try:
            logger.info("Navigating to: %s", url)
            
            # Ensure URL has protocol
            if not url.startswith(("http://", "https://")):
                url = f"https://{url}"
            
            response = page.goto(url, wait_until=wait_until, timeout=30000)

            self.last_action_time = time.time()

            # Wait for page to fully settle after any redirect chains
            try:
                page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass

            try:
                title = page.title()
            except Exception:
                title = ""

            return {
                "ok": True,
                "url": page.url,
                "title": title,
                "status": response.status if response else None,
            }

        except PlaywrightTimeout:
            logger.warning("Navigation timeout: %s", url)
            try:
                return {"ok": True, "url": page.url, "title": page.title(), "status": None}
            except Exception:
                return {"ok": False, "error": f"Navigation timeout after 30s: {url}"}

        except Exception as exc:
            logger.error("Navigation failed: %s", exc)
            # ERR_ABORTED or closed page — reset session so next call gets a fresh page
            if "ERR_ABORTED" in str(exc) or "closed" in str(exc).lower():
                logger.warning("Page closed after navigation error — resetting session")
                try:
                    self.session.cleanup()
                except Exception:
                    pass
                try:
                    self.session = start_global_session(headless=self.session.headless)
                except Exception:
                    pass
            return {"ok": False, "error": str(exc)}
    
    def click(self, target: str, context: Dict[str, Any] = None, timeout: int = 10000) -> Dict[str, Any]:
        """
        Click an element by selector with optional text fallback.
        
        Args:
            target: CSS selector (primary)
            context: Optional context with fallback_text
            timeout: Timeout in milliseconds
        
        Returns:
            Result dict with ok, clicked_element
        """
        page = self.get_page()
        if not page:
            return {"ok": False, "error": "No active page"}
        
        context = context or {}
        fallback_text = context.get("fallback_text")
        
        try:
            logger.info("Clicking: %s (fallback: %s)", target, fallback_text or "none")
            
            clicked = False
            
            # Strategy 1: CSS selector (primary)
            try:
                page.click(target, timeout=timeout)
                clicked = True
                logger.debug("Clicked via CSS selector: %s", target)
            except Exception as exc:
                logger.debug("CSS selector failed: %s", exc)
            
            # Strategy 2: Fallback to text if provided
            if not clicked and fallback_text:
                try:
                    page.get_by_text(fallback_text, exact=False).first.click(timeout=timeout)
                    clicked = True
                    logger.debug("Clicked via fallback text: %s", fallback_text)
                except Exception as exc:
                    logger.debug("Fallback text failed: %s", exc)

            # Strategy 3: Resolve element_index from last interactive elements snapshot
            if not clicked:
                element_index = context.get("element_index")
                if element_index is not None and self.last_interactive_elements:
                    el = next(
                        (e for e in self.last_interactive_elements if e.get("idx") == element_index),
                        None,
                    )
                    if el:
                        if el.get("selector"):
                            try:
                                page.click(el["selector"], timeout=timeout)
                                clicked = True
                                logger.debug(
                                    "Clicked via element_index %d selector: %s",
                                    element_index, el["selector"],
                                )
                            except Exception as exc:
                                logger.debug("element_index selector click failed: %s", exc)
                        if not clicked and el.get("text"):
                            try:
                                page.get_by_text(el["text"], exact=False).first.click(timeout=timeout)
                                clicked = True
                                logger.debug(
                                    "Clicked via element_index %d text: %s",
                                    element_index, el["text"],
                                )
                            except Exception as exc:
                                logger.debug("element_index text click failed: %s", exc)

            if clicked:
                self.last_action_time = time.time()
                return {
                    "ok": True,
                    "clicked_element": target,
                    "url": page.url,
                }
            else:
                return {
                    "ok": False,
                    "error": f"Could not find clickable element: {target} (fallback: {fallback_text})",
                }
        
        except PlaywrightTimeout:
            return {
                "ok": False,
                "error": f"Click timeout after {timeout}ms: {target}",
            }
        
        except Exception as exc:
            logger.error("Click failed: %s", exc)
            return {"ok": False, "error": str(exc)}
    
    def fill(self, field: str, context: Dict[str, Any] = None, timeout: int = 10000) -> Dict[str, Any]:
        """
        Fill a form field.
        
        Args:
            field: CSS selector for the field
            context: Context dict with 'value' key
            timeout: Timeout in milliseconds
        
        Returns:
            Result dict with ok, filled_field
        """
        page = self.get_page()
        if not page:
            return {"ok": False, "error": "No active page"}
        
        context = context or {}
        value = context.get("value", "")
        
        try:
            logger.info("Filling field '%s' with value (length: %d)", field, len(value))
            
            filled = False
            
            # Strategy 1: CSS selector (primary)
            try:
                page.fill(field, value, timeout=timeout)
                filled = True
                logger.debug("Filled via CSS selector: %s", field)
            except Exception as exc:
                logger.debug("CSS selector fill failed: %s", exc)

            # Strategy 2: Resolve element_index from last interactive elements snapshot
            if not filled:
                element_index = context.get("element_index")
                if element_index is not None and self.last_interactive_elements:
                    el = next(
                        (e for e in self.last_interactive_elements if e.get("idx") == element_index),
                        None,
                    )
                    if el:
                        if el.get("selector"):
                            try:
                                page.fill(el["selector"], value, timeout=timeout)
                                filled = True
                                logger.debug(
                                    "Filled via element_index %d selector: %s",
                                    element_index, el["selector"],
                                )
                            except Exception as exc:
                                logger.debug("element_index selector fill failed: %s", exc)
                        if not filled and el.get("name"):
                            name_sel = f'[name="{el["name"]}"]'
                            try:
                                page.fill(name_sel, value, timeout=timeout)
                                filled = True
                                logger.debug(
                                    "Filled via element_index %d name: %s",
                                    element_index, el["name"],
                                )
                            except Exception as exc:
                                logger.debug("element_index name fill failed: %s", exc)

            if filled:
                self.last_action_time = time.time()
                return {
                    "ok": True,
                    "filled_field": field,
                    "value_length": len(value),
                }
            else:
                return {
                    "ok": False,
                    "error": f"Could not find fillable field: {field}",
                }
        
        except PlaywrightTimeout:
            return {
                "ok": False,
                "error": f"Fill timeout after {timeout}ms: {field}",
            }
        
        except Exception as exc:
            logger.error("Fill failed: %s", exc)
            return {"ok": False, "error": str(exc)}
    
    def press_key(self, key: str) -> Dict[str, Any]:
        """
        Press a keyboard key.
        
        Args:
            key: Key name (Enter, Tab, Escape, etc.)
        
        Returns:
            Result dict with ok
        """
        page = self.get_page()
        if not page:
            return {"ok": False, "error": "No active page"}
        
        try:
            logger.info("Pressing key: %s", key)
            page.keyboard.press(key)
            self.last_action_time = time.time()
            return {"ok": True, "key": key}
        
        except Exception as exc:
            logger.error("Key press failed: %s", exc)
            return {"ok": False, "error": str(exc)}
    
    def wait_for(self, condition: str, timeout: int = 10000) -> Dict[str, Any]:
        """
        Wait for a condition.
        
        Args:
            condition: Condition type (load, selector, text, url)
            timeout: Timeout in milliseconds
        
        Returns:
            Result dict with ok
        """
        page = self.get_page()
        if not page:
            return {"ok": False, "error": "No active page"}
        
        try:
            logger.info("Waiting for: %s", condition)
            
            if condition == "load":
                page.wait_for_load_state("load", timeout=timeout)
            elif condition == "networkidle":
                page.wait_for_load_state("networkidle", timeout=timeout)
            elif condition.startswith("selector:"):
                selector = condition.split(":", 1)[1]
                page.wait_for_selector(selector, timeout=timeout)
            elif condition.startswith("text:"):
                text = condition.split(":", 1)[1]
                page.get_by_text(text).wait_for(timeout=timeout)
            elif condition.startswith("url:"):
                target_url = condition.split(":", 1)[1]
                page.wait_for_url(target_url, timeout=timeout)
            else:
                # Descriptive condition string — just wait for DOM to be ready
                page.wait_for_load_state("domcontentloaded", timeout=timeout)
            
            self.last_action_time = time.time()
            return {"ok": True, "condition": condition}
        
        except PlaywrightTimeout:
            return {
                "ok": False,
                "error": f"Wait timeout after {timeout}ms: {condition}",
            }
        
        except Exception as exc:
            logger.error("Wait failed: %s", exc)
            return {"ok": False, "error": str(exc)}
    
    def extract(self, query: str) -> Dict[str, Any]:
        """
        Extract data from the page.
        
        Args:
            query: What to extract (text, links, forms, title, url, all)
        
        Returns:
            Result dict with ok and extracted data
        """
        page = self.get_page()
        if not page:
            return {"ok": False, "error": "No active page"}
        
        try:
            logger.info("Extracting: %s", query)
            
            if query == "url":
                return {"ok": True, "url": page.url}
            
            elif query == "title":
                return {"ok": True, "title": page.title()}
            
            elif query == "text":
                text = page.evaluate("() => document.body.innerText")
                return {"ok": True, "text": text[:5000]}  # Limit to 5000 chars
            
            elif query == "links":
                links = page.evaluate("""
                    () => Array.from(document.querySelectorAll('a')).map(a => ({
                        text: a.innerText?.trim(),
                        href: a.href,
                    })).slice(0, 50)
                """)
                return {"ok": True, "links": links}
            
            elif query == "forms":
                forms = page.evaluate("""
                    () => Array.from(document.querySelectorAll('form')).map(form => ({
                        id: form.id,
                        action: form.action,
                        inputs: Array.from(form.querySelectorAll('input, textarea')).map(input => ({
                            type: input.type,
                            name: input.name,
                            placeholder: input.placeholder,
                        }))
                    }))
                """)
                return {"ok": True, "forms": forms}
            
            elif query == "all":
                return {"ok": True, "state": self.session.get_state_snapshot()}
            
            else:
                # Custom selector
                text = page.locator(query).first.inner_text()
                return {"ok": True, "text": text}
        
        except Exception as exc:
            logger.error("Extract failed: %s", exc)
            return {"ok": False, "error": str(exc)}
    
    def submit(self, form_selector: Optional[str] = None) -> Dict[str, Any]:
        """
        Submit a form.
        
        Args:
            form_selector: Optional form selector (defaults to first form)
        
        Returns:
            Result dict with ok
        """
        page = self.get_page()
        if not page:
            return {"ok": False, "error": "No active page"}
        
        try:
            logger.info("Submitting form: %s", form_selector or "first form")
            
            if form_selector:
                page.locator(form_selector).evaluate("form => form.submit()")
            else:
                page.evaluate("() => document.querySelector('form')?.submit()")
            
            # Wait a bit for navigation
            time.sleep(1)
            
            self.last_action_time = time.time()
            return {
                "ok": True,
                "url": page.url,
            }
        
        except Exception as exc:
            logger.error("Submit failed: %s", exc)
            return {"ok": False, "error": str(exc)}
    
    def get_state(self) -> Dict[str, Any]:
        """
        Get current browser state snapshot.

        Returns:
            State dict with url, title, visible_text, forms, clickables, interactive_elements
        """
        # Ensure session is alive before trying to snapshot
        self.get_page()
        state = self.session.get_state_snapshot()
        self.last_interactive_elements = state.get("interactive_elements") or []
        return state
    
    def screenshot(self, path: Optional[str] = None) -> Optional[bytes]:
        """
        Take a screenshot.
        
        Args:
            path: Optional file path to save
        
        Returns:
            Screenshot bytes or None
        """
        return self.session.take_screenshot(path=path)
