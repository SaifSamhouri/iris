# Verify-After-Action + Loop Breaker — Step 3 Complete

## What Changed

Added **effect verification** after every action and a **loop breaker** to detect and prevent infinite retry loops.

### Core Problems Solved

**Problem 1: Actions succeed but have no effect**
- Before: Click returns `ok=True` but nothing happened
- After: Verify URL or page content changed, fail if no effect detected

**Problem 2: Same failing action retries forever**
- Before: `click(".button")` fails 50 times on same page
- After: Loop breaker stops after 3 attempts of same action on same page

**Problem 3: No visibility into why retries happen**
- Before: Logs show "retrying step" with no context
- After: Clear signatures showing action + target + page + phase

---

## New File

### `autonomy/action_verifier.py`

Provides three key components:

#### 1. **ActionSignature**
Unique fingerprint for an action attempt:
```python
ActionSignature(
    action="click",
    target=".submit-button",
    page_url="https://example.com/form",
    page_fingerprint="a3f8d2...",  # MD5 of URL + title + text
    phase_objective="Submit login form"
)
```

#### 2. **LoopDetector**
Tracks action signatures and breaks loops:
- Max 3 attempts per signature
- Resets on success
- Times out stale signatures after 5 minutes
- Returns clear error messages

#### 3. **verify_action_effect()**
Verifies actions had expected effects:

| Action | Verification |
|--------|-------------|
| **navigate** | URL changed to target domain |
| **click** | URL changed OR page content changed |
| **fill** | Executor reported success |
| **submit** | URL changed OR page content changed |
| **wait** | Self-verifying (timeout = failure) |
| **extract/press_key/done** | No verification needed |

---

## Modified Files

### `autonomy/task_executor.py`

#### Added Components
- `LoopDetector` instance in `__init__`
- `_capture_browser_state()` helper method
- Before/after state capture in `_execute_step()`
- Loop detection check BEFORE execution
- Effect verification AFTER execution
- Attempt recording for loop detector

#### Execution Flow (New)
```
1. Capture before state (URL, title, text, fingerprint)
2. Build action signature
3. Check loop detector → Break if 3+ attempts
4. Execute action
5. Capture after state
6. Verify effect → Fail if no detectable change
7. Record attempt (success/failure)
8. Return result
```

---

## How It Works

### Loop Detection

**Signature Generation:**
```python
signature = ActionSignature(
    action="click",
    target="#submit-btn",
    page_url="https://example.com/login",
    page_fingerprint="a3f8d2e1...",
    phase_objective="Log in to account"
)
key = signature.to_key()  # MD5 hash of all fields
```

**Attempt Tracking:**
```python
# First attempt
loop_detector.record_attempt(signature, success=False)
# attempt_counts[key] = 1

# Second attempt (same signature)
loop_detector.record_attempt(signature, success=False)
# attempt_counts[key] = 2

# Third attempt (same signature)
loop_detector.record_attempt(signature, success=False)
# attempt_counts[key] = 3

# Fourth attempt → BLOCKED
should_break, reason = loop_detector.should_break_loop(signature)
# (True, "Loop detected: click '#submit-btn' failed 3 times on same page")
```

**Success Resets Counter:**
```python
loop_detector.record_attempt(signature, success=True)
# Deletes attempt_counts[key] — fresh start
```

---

### Effect Verification

#### Navigate Verification
```python
before = {"url": "https://example.com"}
after = {"url": "https://example.com/dashboard"}

verify_action_effect("navigate", "https://example.com/dashboard", before, after, result)
# (True, None) — URL changed to target domain
```

#### Click Verification
```python
before = {
    "url": "https://example.com/page",
    "fingerprint": "abc123..."
}
after = {
    "url": "https://example.com/page",
    "fingerprint": "def456..."  # Content changed
}

verify_action_effect("click", ".button", before, after, result)
# (True, None) — Page content changed
```

**Failure Case:**
```python
before = after = {
    "url": "https://example.com/page",
    "fingerprint": "abc123..."  # Same fingerprint
}

verify_action_effect("click", ".button", before, after, result)
# (False, "Click had no detectable effect (URL and content unchanged)")
```

---

## Page Fingerprinting

```python
def compute_page_fingerprint(page_url, page_title, visible_text):
    # Normalize URL (remove query/fragment)
    normalized_url = "https://example.com/page"
    
    # Combine key elements
    parts = [
        normalized_url,
        page_title[:100],
        visible_text[:500]
    ]
    
    # MD5 hash
    return hashlib.md5("|".join(parts).encode()).hexdigest()
```

**Why fingerprinting?**
- Detects page content changes even when URL stays same
- Catches dynamic updates (modals, AJAX, etc.)
- Lightweight (only 500 chars of text)

---

## Example: Loop Detection in Action

### Scenario: Broken button click

```python
# Attempt 1
action = "click"
target = ".submit-button"
page_url = "https://example.com/form"
fingerprint = "a3f8d2..."

# Execute → Fails (button doesn't exist)
# Record attempt: attempt_counts[sig_key] = 1

# Attempt 2 (same signature)
# Execute → Fails again
# Record attempt: attempt_counts[sig_key] = 2

# Attempt 3 (same signature)
# Execute → Fails again
# Record attempt: attempt_counts[sig_key] = 3

# Attempt 4 (same signature)
# Loop detector check BEFORE execution:
should_break, reason = loop_detector.should_break_loop(signature)
# Returns: (True, "Loop detected: click '.submit-button' failed 3 times on same page")

# Step marked as failed with loop error
# Phase fails or advances to next phase
# NO MORE RETRIES
```

---

## What This Fixes

### ✅ Problem: Click succeeds but nothing happens
- **Before**: Executor returns `ok=True`, task continues
- **After**: Verification detects no URL/content change, marks as failed

### ✅ Problem: Same action retries forever
- **Before**: 50 iterations of `click(".button")` on same page
- **After**: Loop breaker stops after 3 attempts

### ✅ Problem: Different pages treated as same retry
- **Before**: `click(".next")` on page 1 and page 2 counted as same action
- **After**: Page fingerprint makes them distinct signatures

### ✅ Problem: Stale retry counters persist
- **Before**: Old failed attempts block new attempts hours later
- **After**: 5-minute timeout resets stale signatures

---

## Benefits

✅ **Prevents infinite loops** — Max 3 attempts per signature  
✅ **Detects ineffective actions** — Verifies URL or content changed  
✅ **Clear failure messages** — "Loop detected: click X failed 3 times"  
✅ **Page-aware** — Same action on different pages = different signatures  
✅ **Success resets counters** — Successful actions clear retry history  
✅ **Timeout protection** — Stale signatures expire after 5 minutes  

---

## Configuration

```python
# In TaskExecutor.__init__
self.loop_detector = LoopDetector(max_attempts=3)

# Can be adjusted:
loop_detector = LoopDetector(
    max_attempts=5,           # Allow 5 attempts instead of 3
    timeout_seconds=600.0     # 10-minute timeout instead of 5
)
```

---

## Edge Cases Handled

### 1. **Browser not available**
- `_capture_browser_state()` returns `None`
- Verification skipped gracefully
- Loop detection skipped

### 2. **State capture fails**
- Logged as warning
- Returns `None`
- Execution continues without verification

### 3. **Signature variable undefined**
- Only created if `before_state` exists
- Recording only happens if signature was created
- No crashes

### 4. **Success after failures**
- `record_attempt(signature, success=True)` deletes counter
- Fresh start for that signature

---

## Files Modified

- ✅ `autonomy/action_verifier.py` — New verification + loop detection
- ✅ `autonomy/task_executor.py` — Integrated verifier + loop breaker
- ✅ `autonomy/VERIFY_AND_LOOP_BREAKER_README.md` — This file

---

## Phase 4 Rebuild Complete! 🎉

All three steps implemented:

1. ✅ **CDP attach + persistent profile** — Real Chrome with real sessions
2. ✅ **Typed action contract** — CSS selectors, structured waits, validated actions
3. ✅ **Verify-after-action + loop breaker** — Effect verification, retry loop prevention

The autonomous browser is now:
- **Fast** — No more excessive LLM calls per step
- **Reliable** — Typed actions, effect verification, loop breaking
- **Real** — CDP attach to user's Chrome with real sessions

Ready for production testing.
