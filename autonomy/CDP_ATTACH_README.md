# CDP Attach Implementation — Step 1 Complete

## What Changed

Replaced `playwright_session.py` browser launch with a three-tier CDP attach strategy:

### Strategy 1: CDP Attach to Running Chrome
- Tries to connect to Chrome at `localhost:9222`
- Uses existing browser context and pages if available
- **Benefit**: Attaches to user's real Chrome with real sessions, cookies, and state
- **Connection mode**: `cdp_attach`

### Strategy 2: Auto-Launch Chrome with Debug Port
- Launches Chrome with `--remote-debugging-port=9222`
- Attaches via CDP after launch
- **Benefit**: Gets a real Chrome instance with CDP control
- **Connection mode**: `cdp_auto_launch`

### Strategy 3: Persistent Context Fallback
- Uses `launch_persistent_context()` with `~/.iris/chrome_profile`
- Maintains persistent session state across restarts
- **Benefit**: Stable sessions without requiring running Chrome
- **Connection mode**: `persistent_context`

### Strategy 4: Standard Launch (Non-Chromium)
- Fallback for Firefox/WebKit
- **Connection mode**: `standard_launch`

## Key Implementation Details

### New Fields
- `connection_mode`: Tracks which strategy succeeded
- `chrome_process`: Manages auto-launched Chrome process

### CDP Attach Behavior
- **Always creates a new page** — Does NOT reuse existing tabs
- Iris opens a fresh tab in your Chrome instead of hijacking your current tab
- Uses existing context if available, creates new one if needed

### Cleanup Behavior
- **CDP attach mode**: Does NOT close user's browser/context/page
- **Auto-launch mode**: Terminates the Chrome process we spawned
- **Persistent context**: Closes context normally
- **Standard launch**: Closes browser normally

### Chrome Executable Paths (macOS)
```python
chrome_paths = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
]
```

## How to Use

### Basic Usage
```python
from autonomy.playwright_session import PlaywrightSession

session = PlaywrightSession(headless=False)
session.start()  # Tries CDP attach → auto-launch → persistent context

print(f"Connection mode: {session.connection_mode}")
page = session.get_page()
page.goto("https://example.com")

session.stop()
```

### To Enable CDP Attach to Running Chrome
Launch Chrome manually with debug port:
```bash
/Applications/Google\ Chrome.app/Contents/MacOS/Google\ Chrome \
  --remote-debugging-port=9222 \
  --no-first-run \
  --no-default-browser-check
```

Then Iris will attach to that instance.

## Testing

Run the test script:
```bash
python test_cdp_attach.py
```

Expected output:
- Logs showing which strategy succeeded
- Connection mode printed
- Navigation to example.com
- Clean shutdown

## What This Fixes

### Problem 1: Wrong Browser (FIXED)
- **Before**: `browser.new_context()` created fresh isolated context
- **After**: CDP attach uses real Chrome with real sessions

### Problem 2: No Real Sessions (FIXED)
- **Before**: No cookies, no login state, bot detection
- **After**: 
  - Strategy 1: Full user session state
  - Strategy 2: Real Chrome instance
  - Strategy 3: Persistent profile with saved sessions

### Problem 3: Automation Detection (IMPROVED)
- **Before**: Fresh context looked like automation
- **After**: Real Chrome or persistent profile reduces bot signals

## Next Steps

- **Step 2**: Typed action contract (replace freeform strings)
- **Step 3**: Verify-after-action + loop breaker

## Tradeoffs

### CDP Attach (Strategy 1)
- ✅ Best UX: real sessions, real state
- ✅ Lowest bot suspicion
- ⚠️ Requires user to launch Chrome with debug port
- ⚠️ Can interfere with user's browsing

### Auto-Launch (Strategy 2)
- ✅ Automatic, no user setup
- ✅ Real Chrome instance
- ⚠️ Fresh context, no existing sessions
- ⚠️ Spawns new Chrome process

### Persistent Context (Strategy 3)
- ✅ Automatic fallback
- ✅ Sessions persist across runs
- ✅ Safe isolation from user's main browser
- ⚠️ Not the user's actual daily browser state

## Fixes Applied

### Fix 1: Tab Hijacking (Critical)
- **Problem**: CDP attach was reusing `pages[0]`, taking over user's current tab
- **Fix**: Always call `self.context.new_page()` to open a fresh tab
- **Impact**: Iris no longer navigates away from what you were looking at

### Fix 2: Confusing Global Type (Cosmetic)
- **Problem**: `_active_context: Optional[BrowserContext]` but stored `PlaywrightSession`
- **Fix**: Renamed to `_active_session: Optional[PlaywrightSession]`
- **Impact**: Code is now clearer and type-correct

## Files Modified

- `autonomy/playwright_session.py`: Complete rewrite of `start()` method
- `test_cdp_attach.py`: New test script
- `autonomy/CDP_ATTACH_README.md`: This file
