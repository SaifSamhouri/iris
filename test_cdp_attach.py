#!/usr/bin/env python3
"""
Test script for CDP attach functionality.

Tests the three-tier fallback strategy:
1. CDP attach to running Chrome
2. Auto-launch Chrome with debug port
3. Persistent context fallback
"""

import logging
import sys
from autonomy.playwright_session import PlaywrightSession

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)

logger = logging.getLogger(__name__)


def test_session_start():
    """Test starting a Playwright session with CDP attach."""
    logger.info("=" * 60)
    logger.info("Testing Playwright CDP attach strategy")
    logger.info("=" * 60)
    
    session = PlaywrightSession(headless=False)
    
    if not session.start():
        logger.error("Failed to start session")
        return False
    
    logger.info(f"Session started successfully!")
    logger.info(f"Connection mode: {session.connection_mode}")
    logger.info(f"Page URL: {session.get_current_url()}")
    
    # Navigate to a test page
    logger.info("\nNavigating to example.com...")
    page = session.get_page()
    if page:
        page.goto("https://example.com")
        logger.info(f"Current URL: {page.url}")
        logger.info(f"Page title: {page.title()}")
    
    # Cleanup
    logger.info("\nCleaning up session...")
    session.stop()
    logger.info("Session stopped successfully")
    
    return True


if __name__ == "__main__":
    try:
        success = test_session_start()
        sys.exit(0 if success else 1)
    except Exception as exc:
        logger.error(f"Test failed with exception: {exc}", exc_info=True)
        sys.exit(1)
