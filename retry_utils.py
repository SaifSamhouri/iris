"""Retry utility with exponential backoff for transient failures."""

import time
import logging
from typing import Callable, Type, Tuple, Any, Optional

logger = logging.getLogger("iris.retry")


def retry_with_backoff(
    func: Callable,
    max_retries: int = 3,
    initial_delay: float = 0.5,
    backoff_factor: float = 2.0,
    max_delay: float = 10.0,
    retry_on: Tuple[Type[Exception], ...] = (Exception,),
    on_retry: Optional[Callable[[int, Exception], None]] = None,
) -> Any:
    """
    Execute a function with exponential backoff retry logic.

    Args:
        func: Function to execute (must not require arguments)
        max_retries: Maximum number of retry attempts
        initial_delay: Initial delay in seconds before first retry
        backoff_factor: Multiplier for delay after each retry
        max_delay: Maximum delay cap in seconds
        retry_on: Tuple of exception types to retry on
        on_retry: Optional callback called on each retry (attempt_num, exception)

    Returns:
        The result of func() if successful

    Raises:
        The last exception if all retries are exhausted
    """
    last_exception = None
    delay = initial_delay

    for attempt in range(max_retries + 1):
        try:
            return func()
        except retry_on as e:
            last_exception = e
            if attempt == max_retries:
                logger.error(
                    "Retry exhausted after %d attempts for %s: %s",
                    max_retries, func.__name__, e
                )
                raise

            if on_retry:
                on_retry(attempt + 1, e)

            logger.warning(
                "Retry %d/%d for %s after %.2fs: %s",
                attempt + 1, max_retries, func.__name__, delay, e
            )
            time.sleep(min(delay, max_delay))
            delay *= backoff_factor

    raise last_exception  # Should never reach here


def retry_with_backoff_async(
    func: Callable,
    max_retries: int = 3,
    initial_delay: float = 0.5,
    backoff_factor: float = 2.0,
    max_delay: float = 10.0,
    retry_on: Tuple[Type[Exception], ...] = (Exception,),
) -> Any:
    """
    Async-compatible version of retry_with_backoff.
    Returns a function that can be called with arguments.
    """
    def wrapper(*args, **kwargs):
        def _inner():
            return func(*args, **kwargs)
        return retry_with_backoff(
            _inner,
            max_retries=max_retries,
            initial_delay=initial_delay,
            backoff_factor=backoff_factor,
            max_delay=max_delay,
            retry_on=retry_on,
        )
    return wrapper
