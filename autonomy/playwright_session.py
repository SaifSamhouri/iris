"""
Playwright browser session manager.

Manages browser/context/page lifecycle for autonomous web tasks.
Launches in HEADED mode by default so you can watch Iris work (Jarvis-style).

CDP attach strategy:
1. Try to attach to running Chrome at localhost:9222
2. Auto-launch Chrome with --remote-debugging-port=9222 and attach
3. Fall back to launch_persistent_context() with ~/.iris/chrome_profile
"""

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Optional, Dict, Any
from playwright.sync_api import sync_playwright, Browser, BrowserContext, Page, Playwright, Error as PlaywrightError

logger = logging.getLogger("iris.autonomy.playwright")

# Global session (used by start_global_session)
_active_session: Optional["PlaywrightSession"] = None


class PlaywrightSession:
    """
    Manages a Playwright browser session for autonomous web tasks.
    
    Launches in headed mode by default for visibility (Jarvis-style).
    """
    
    def __init__(
        self,
        headless: bool = False,
        browser_type: str = "chromium",
        viewport_width: int = 1280,
        viewport_height: int = 720,
    ):
        """
        Initialize a Playwright session.
        
        Args:
            headless: Run browser in headless mode (default False for visibility)
            browser_type: Browser to use (chromium, firefox, webkit)
            viewport_width: Browser viewport width
            viewport_height: Browser viewport height
        """
        self.headless = headless
        self.browser_type = browser_type
        self.viewport_width = viewport_width
        self.viewport_height = viewport_height
        
        self.playwright: Optional[Playwright] = None
        self.browser: Optional[Browser] = None
        self.context: Optional[BrowserContext] = None
        self.page: Optional[Page] = None
        
        self.started = False
        self.start_time: Optional[float] = None
        self.connection_mode: Optional[str] = None
        self.chrome_process: Optional[subprocess.Popen] = None
    
    def start(self) -> bool:
        """
        Start the Playwright browser session using CDP attach strategy.
        
        Strategy:
        1. Try to attach to running Chrome at localhost:9222
        2. Auto-launch Chrome with --remote-debugging-port=9222 and attach
        3. Fall back to launch_persistent_context() with ~/.iris/chrome_profile
        
        Returns:
            True if successful, False otherwise
        """
        if self.started:
            logger.warning("Playwright session already started")
            return True
        
        try:
            logger.info(
                "Starting Playwright session: browser=%s headless=%s viewport=%dx%d",
                self.browser_type,
                self.headless,
                self.viewport_width,
                self.viewport_height,
            )
            
            # Launch Playwright
            self.playwright = sync_playwright().start()
            
            # Only support chromium for CDP attach
            if self.browser_type != "chromium":
                logger.warning("CDP attach only supports chromium, falling back to standard launch")
                return self._fallback_launch()
            
            # Strategy 1: Try to attach to running Chrome at localhost:9222
            if self._try_cdp_attach():
                return True

            # Strategy 2: Persistent context with real Chrome profile
            logger.info("CDP attach failed, using persistent context")
            return self._try_persistent_context()
        
        except Exception as exc:
            logger.error("Failed to start Playwright session: %s", exc)
            self.cleanup()
            return False
    
    def _try_cdp_attach(self) -> bool:
        """
        Try to attach to a running Chrome instance at localhost:9222.
        
        Returns:
            True if successful, False otherwise
        """
        try:
            logger.info("Attempting to attach to running Chrome at localhost:9222")
            self.browser = self.playwright.chromium.connect_over_cdp("http://127.0.0.1:9222")
            
            # Get existing contexts or create new one
            contexts = self.browser.contexts
            if contexts:
                logger.info("Using existing browser context from running Chrome")
                self.context = contexts[0]
            else:
                logger.info("Creating new context in running Chrome")
                self.context = self.browser.new_context(
                    viewport={"width": self.viewport_width, "height": self.viewport_height},
                )
            
            # Always create a new page (don't hijack user's current tab)
            logger.info("Creating new page in running Chrome")
            self.page = self.context.new_page()
            self.page.set_default_timeout(30000)

            # Verify the page is actually live
            try:
                if self.page.is_closed():
                    logger.info("CDP page created but immediately closed")
                    return False
            except Exception as e:
                logger.info("CDP page liveness check failed: %s", e)
                return False

            self.started = True
            self.start_time = time.time()
            self.connection_mode = "cdp_attach"

            logger.info("Successfully attached to running Chrome via CDP")
            return True

        except Exception as exc:
            logger.info("CDP attach to running Chrome failed: %s", exc)
            return False
    
    def _try_auto_launch_and_attach(self) -> bool:
        """
        Auto-launch Chrome with --remote-debugging-port=9222 and attach via CDP.
        
        Returns:
            True if successful, False otherwise
        """
        try:
            logger.info("Auto-launching Chrome with debug port 9222")
            
            # Find Chrome executable
            chrome_paths = [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
            ]
            
            chrome_path = None
            for path in chrome_paths:
                if os.path.exists(path):
                    chrome_path = path
                    break
            
            if not chrome_path:
                logger.info("Chrome executable not found in standard locations")
                return False
            
            # Launch Chrome with debug port
            chrome_args = [
                chrome_path,
                "--remote-debugging-port=9222",
                "--no-first-run",
                "--no-default-browser-check",
            ]
            
            if self.headless:
                chrome_args.append("--headless=new")
            
            self.chrome_process = subprocess.Popen(
                chrome_args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            
            # Wait for Chrome to start
            time.sleep(2)
            
            # Try to attach
            logger.info("Attempting to attach to auto-launched Chrome")
            self.browser = self.playwright.chromium.connect_over_cdp("http://127.0.0.1:9222")
            
            # Create new context
            self.context = self.browser.new_context(
                viewport={"width": self.viewport_width, "height": self.viewport_height},
            )
            
            # Create new page
            self.page = self.context.new_page()
            self.page.set_default_timeout(30000)
            
            self.started = True
            self.start_time = time.time()
            self.connection_mode = "cdp_auto_launch"
            
            logger.info("Successfully auto-launched Chrome and attached via CDP")
            return True
        
        except Exception as exc:
            logger.info("Auto-launch and CDP attach failed: %s", exc)
            if self.chrome_process:
                try:
                    self.chrome_process.terminate()
                    self.chrome_process = None
                except Exception:
                    pass
            return False
    
    def _try_persistent_context(self) -> bool:
        """
        Fall back to launch_persistent_context() with ~/.iris/chrome_profile.
        
        Returns:
            True if successful, False otherwise
        """
        try:
            logger.info("Using persistent context at ~/.iris/chrome_profile")
            
            # Create profile directory
            profile_dir = Path.home() / ".iris" / "chrome_profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            
            # Launch with persistent context — prefer real Chrome over bundled Chromium
            launch_kwargs = dict(
                headless=self.headless,
                viewport={"width": self.viewport_width, "height": self.viewport_height},
                args=["--disable-blink-features=AutomationControlled"],
            )
            try:
                self.context = self.playwright.chromium.launch_persistent_context(
                    str(profile_dir), channel="chrome", **launch_kwargs
                )
            except Exception:
                self.context = self.playwright.chromium.launch_persistent_context(
                    str(profile_dir), **launch_kwargs
                )
            
            # Get or create page
            pages = self.context.pages
            if pages:
                self.page = pages[0]
            else:
                self.page = self.context.new_page()
            
            self.page.set_default_timeout(30000)
            self.started = True
            self.start_time = time.time()
            self.connection_mode = "persistent_context"
            
            logger.info("Successfully started with persistent context")
            return True
        
        except Exception as exc:
            logger.error("Persistent context launch failed: %s", exc)
            return False
    
    def _fallback_launch(self) -> bool:
        """
        Fallback to standard Playwright launch for non-chromium browsers.
        
        Returns:
            True if successful, False otherwise
        """
        try:
            if self.browser_type == "firefox":
                launcher = self.playwright.firefox
            elif self.browser_type == "webkit":
                launcher = self.playwright.webkit
            else:
                launcher = self.playwright.chromium
            
            self.browser = launcher.launch(headless=self.headless)
            self.context = self.browser.new_context(
                viewport={"width": self.viewport_width, "height": self.viewport_height},
            )
            self.page = self.context.new_page()
            self.page.set_default_timeout(30000)
            
            self.started = True
            self.start_time = time.time()
            self.connection_mode = "standard_launch"
            
            logger.info("Successfully started with standard launch")
            return True
        
        except Exception as exc:
            logger.error("Standard launch failed: %s", exc)
            return False
    
    def stop(self):
        """Stop the Playwright session and cleanup resources."""
        if not self.started:
            return
        
        logger.info("Stopping Playwright session")
        self.cleanup()
        self.started = False
    
    def cleanup(self):
        """Cleanup Playwright resources."""
        try:
            # For CDP attach, don't close the page/context/browser
            # as they belong to the user's running Chrome
            if self.connection_mode == "cdp_attach":
                logger.info("CDP attach mode: not closing user's browser")
                self.page = None
                self.context = None
                self.browser = None
            else:
                if self.page:
                    self.page.close()
                    self.page = None
                
                if self.context:
                    self.context.close()
                    self.context = None
                
                if self.browser:
                    self.browser.close()
                    self.browser = None
            
            # Terminate auto-launched Chrome process
            if self.chrome_process:
                try:
                    logger.info("Terminating auto-launched Chrome process")
                    self.chrome_process.terminate()
                    self.chrome_process.wait(timeout=5)
                except Exception as exc:
                    logger.warning("Failed to terminate Chrome process: %s", exc)
                    try:
                        self.chrome_process.kill()
                    except Exception:
                        pass
                finally:
                    self.chrome_process = None
            
            if self.playwright:
                self.playwright.stop()
                self.playwright = None
        
        except Exception as exc:
            logger.warning("Error during Playwright cleanup: %s", exc)
    
    def get_page(self) -> Optional[Page]:
        """Get the active page."""
        return self.page
    
    def get_context(self) -> Optional[BrowserContext]:
        """Get the browser context."""
        return self.context
    
    def is_active(self) -> bool:
        """Check if session is active and the page is still alive."""
        if not self.started or self.page is None:
            return False
        try:
            if self.page.is_closed():
                self.started = False
                self.page = None
                return False
            return True
        except Exception:
            self.started = False
            self.page = None
            return False
    
    def get_current_url(self) -> Optional[str]:
        """Get the current page URL."""
        if not self.page:
            return None
        try:
            return self.page.url
        except Exception:
            return None
    
    def get_current_title(self) -> Optional[str]:
        """Get the current page title."""
        if not self.page:
            return None
        try:
            return self.page.title()
        except Exception:
            return None
    
    def take_screenshot(self, path: Optional[str] = None) -> Optional[bytes]:
        """
        Take a screenshot of the current page.
        
        Args:
            path: Optional file path to save screenshot
        
        Returns:
            Screenshot bytes or None
        """
        if not self.page:
            return None
        
        try:
            return self.page.screenshot(path=path, full_page=False)
        except Exception as exc:
            logger.warning("Failed to take screenshot: %s", exc)
            return None
    
    def get_state_snapshot(self) -> Dict[str, Any]:
        """
        Get a snapshot of current browser state.
        
        Returns:
            Dict with url, title, visible_text, forms, links, etc.
        """
        if not self.page:
            return {}
        
        try:
            # Get basic page info
            url = self.page.url
            title = self.page.title()
            
            # Get visible text (limit to first 2000 chars)
            visible_text = self.page.evaluate("""
                () => {
                    const text = document.body.innerText || '';
                    return text.substring(0, 2000);
                }
            """)
            
            # Get forms
            forms = self.page.evaluate("""
                () => {
                    return Array.from(document.querySelectorAll('form')).map(form => ({
                        id: form.id,
                        name: form.name,
                        action: form.action,
                        inputs: Array.from(form.querySelectorAll('input, textarea, select')).map(input => ({
                            type: input.type,
                            name: input.name,
                            id: input.id,
                            placeholder: input.placeholder,
                            required: input.required,
                        }))
                    }));
                }
            """)
            
            # Get clickable elements (buttons, links)
            clickables = self.page.evaluate("""
                () => {
                    const elements = [];
                    
                    // Buttons
                    document.querySelectorAll('button').forEach(btn => {
                        if (btn.offsetParent !== null) {  // visible
                            elements.push({
                                type: 'button',
                                text: btn.innerText?.trim(),
                                id: btn.id,
                                class: btn.className,
                            });
                        }
                    });
                    
                    // Links (limit to first 20)
                    const links = Array.from(document.querySelectorAll('a')).slice(0, 20);
                    links.forEach(link => {
                        if (link.offsetParent !== null) {
                            elements.push({
                                type: 'link',
                                text: link.innerText?.trim(),
                                href: link.href,
                            });
                        }
                    });
                    
                    return elements;
                }
            """)
            
            # Extract numbered interactive element inventory for grounded LLM targeting.
            # The LLM picks by index rather than inventing CSS selectors.
            interactive_elements = self.page.evaluate("""
                () => {
                    const results = [];
                    const seen = new Set();
                    let idx = 1;

                    const isVisible = el => {
                        if (el.type === 'hidden') return false;
                        const s = getComputedStyle(el);
                        if (s.display === 'none' || s.visibility === 'hidden') return false;
                        return true;
                    };

                    const add = (el, type) => {
                        if (!isVisible(el)) return;
                        const text = (
                            el.innerText ||
                            el.value ||
                            el.placeholder ||
                            el.getAttribute('aria-label') ||
                            el.getAttribute('title') ||
                            ''
                        ).trim().slice(0, 60);
                        const name = el.name || el.id || '';
                        const key = type + '|' + text + '|' + name;
                        if (seen.has(key) || (!text && !name)) return;
                        seen.add(key);
                        const selector = el.id
                            ? '#' + el.id
                            : el.name
                                ? '[name="' + el.name + '"]'
                                : null;
                        results.push({ idx: idx++, type, text, name, selector });
                    };

                    document.querySelectorAll(
                        'a[href], button, input:not([type="hidden"]), textarea, select'
                    ).forEach(el => {
                        const tag = el.tagName.toLowerCase();
                        if (tag === 'input' || tag === 'textarea' || tag === 'select') {
                            add(el, 'input');
                        } else {
                            add(el, tag === 'button' ? 'button' : 'link');
                        }
                    });

                    return results.slice(0, 40);
                }
            """)

            return {
                "url": url,
                "title": title,
                "visible_text": visible_text,
                "forms": forms,
                "clickables": clickables,
                "interactive_elements": interactive_elements,
                "timestamp": time.time(),
            }
        
        except Exception as exc:
            logger.warning("Failed to get state snapshot: %s", exc)
            return {
                "url": self.get_current_url(),
                "title": self.get_current_title(),
                "error": str(exc),
            }


# Global session management

def get_global_session() -> Optional[PlaywrightSession]:
    """Get the global Playwright session if active."""
    global _active_session
    if _active_session and _active_session.is_active():
        return _active_session
    return None


def start_global_session(headless: bool = False) -> PlaywrightSession:
    """
    Start or get the global Playwright session.
    
    Args:
        headless: Run in headless mode (default False for visibility)
    
    Returns:
        PlaywrightSession instance
    """
    global _active_session
    
    # Return existing session if active (is_active() also does a live page check)
    if _active_session and _active_session.is_active():
        logger.info("Reusing existing Playwright session")
        return _active_session

    # Stale session — clean it up before creating a fresh one
    if _active_session:
        logger.info("Previous session page is dead, cleaning up and starting fresh")
        try:
            _active_session.cleanup()
        except Exception:
            pass
        _active_session = None

    # Create new session — retry once if the page dies immediately after start
    for attempt in range(2):
        session = PlaywrightSession(headless=headless)
        if not session.start():
            continue
        # Verify the page is actually alive (CDP attach can give a dead context)
        if session.is_active():
            _active_session = session
            return session
        logger.warning("Session started but page is already dead (attempt %d) — retrying", attempt + 1)
        try:
            session.cleanup()
        except Exception:
            pass

    raise RuntimeError("Failed to start a live Playwright session after 2 attempts")


def stop_global_session():
    """Stop the global Playwright session."""
    global _active_session
    if _active_session:
        _active_session.stop()
        _active_session = None
