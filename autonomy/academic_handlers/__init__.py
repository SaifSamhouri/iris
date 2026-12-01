"""
Academic platform handlers for site-agnostic assignment automation.

This package implements a handler registry pattern inspired by AuthController
playbooks. Each platform (D2L, LocalCode, ZyBooks, Codio) provides a dedicated
handler. The registry selects the right one at plan time based on goal/url/path
hints, and the executor delegates phase work to it.
"""

from autonomy.academic_handlers.registry import AcademicHandlerRegistry, get_handler_for_goal

__all__ = ["AcademicHandlerRegistry", "get_handler_for_goal"]
