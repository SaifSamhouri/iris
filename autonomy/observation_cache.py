"""
Observation cache — stores last rich observation for active task only.

Avoids redundant expensive observations when state hasn't changed.
"""

import logging
import threading
import time
from typing import Optional

logger = logging.getLogger("iris.autonomy.observation_cache")

# Cache state
_cache_lock = threading.Lock()
_cached_observation: Optional["Observation"] = None
_cache_session_id: Optional[str] = None
_cache_timestamp: float = 0.0

# Cache freshness threshold (seconds)
CACHE_FRESHNESS_SECONDS = 5.0


def cache_observation(session_id: str, observation: "Observation"):
    """
    Cache an observation for a task session.
    
    Args:
        session_id: Task session ID
        observation: Observation object to cache
    """
    global _cached_observation, _cache_session_id, _cache_timestamp
    
    with _cache_lock:
        _cached_observation = observation
        _cache_session_id = session_id
        _cache_timestamp = time.time()
    
    logger.debug(
        "Cached observation for session %s (quality: %s)",
        session_id,
        observation.quality.value if hasattr(observation, "quality") else "unknown",
    )


def get_cached_observation(session_id: str, max_age_seconds: float = CACHE_FRESHNESS_SECONDS) -> Optional["Observation"]:
    """
    Get cached observation if fresh enough.
    
    Args:
        session_id: Task session ID
        max_age_seconds: Maximum age of cached observation
    
    Returns:
        Cached Observation or None if stale/missing
    """
    with _cache_lock:
        # Check if cache is for this session
        if _cache_session_id != session_id:
            return None
        
        # Check if cache is fresh
        age = time.time() - _cache_timestamp
        if age > max_age_seconds:
            logger.debug("Cached observation stale (age: %.1fs)", age)
            return None
        
        logger.debug("Using cached observation (age: %.1fs)", age)
        return _cached_observation


def invalidate_cache(session_id: Optional[str] = None):
    """
    Invalidate cached observation.
    
    Args:
        session_id: Optional session ID to invalidate (None = all)
    """
    global _cached_observation, _cache_session_id, _cache_timestamp
    
    with _cache_lock:
        if session_id is None or _cache_session_id == session_id:
            _cached_observation = None
            _cache_session_id = None
            _cache_timestamp = 0.0
            logger.debug("Invalidated observation cache")


def is_cache_fresh(session_id: str, max_age_seconds: float = CACHE_FRESHNESS_SECONDS) -> bool:
    """
    Check if cache is fresh for a session.
    
    Args:
        session_id: Task session ID
        max_age_seconds: Maximum age threshold
    
    Returns:
        True if cache is fresh, False otherwise
    """
    with _cache_lock:
        if _cache_session_id != session_id:
            return False
        
        age = time.time() - _cache_timestamp
        return age <= max_age_seconds
