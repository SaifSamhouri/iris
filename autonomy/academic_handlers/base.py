"""
Base class and result contract for academic platform handlers.

Every platform handler must subclass AcademicHandler and implement
handle_phase(). The executor calls handle_phase() instead of falling through
to generic LLM micro-planning when a phase has a recognized handler_key.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from autonomy.task_models import TaskSession, TaskPhase

logger = logging.getLogger("iris.academic_handlers.base")


class HandlerOutcome(Enum):
    """Result of a handler's attempt to handle a phase."""
    COMPLETED = "completed"
    DEFERRED = "deferred"
    NEEDS_APPROVAL = "needs_approval"
    FAILED = "failed"


@dataclass
class PhaseResult:
    """
    Structured result returned from a handler's handle_phase() call.

    outcome:
        COMPLETED     — handler finished the phase; executor should mark complete and advance.
        DEFERRED      — handler cannot proceed right now; executor falls back to generic planner.
        NEEDS_APPROVAL — handler prepared an irreversible action and needs user approval before
                         proceeding; executor should gate on approval flow.
        FAILED        — handler hit an unrecoverable error; executor should surface the error.

    message:    Human-readable summary for checkpointing / user feedback.
    data:       Optional key/value pairs the handler wants persisted into session.context.
    approval_description: Set when outcome is NEEDS_APPROVAL; describes what will be submitted.
    """
    outcome: HandlerOutcome
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    approval_description: Optional[str] = None


class AcademicHandler(ABC):
    """
    Abstract base for an academic platform handler.

    Subclasses implement handle_phase() for each phase_type they own.
    The registry selects the right subclass; the executor calls handle_phase().
    """

    handler_key: str = "base"

    def can_handle(self, phase_type: str) -> bool:
        """Return True if this handler knows how to execute the given phase_type."""
        return phase_type in self.supported_phase_types()

    def supported_phase_types(self) -> list[str]:
        """Return the list of phase_type strings this handler owns."""
        return []

    @abstractmethod
    def handle_phase(
        self,
        executor: Any,
        session: "TaskSession",
        phase: "TaskPhase",
    ) -> PhaseResult:
        """
        Execute the work for the given phase.

        Args:
            executor:   The TaskExecutor instance (gives access to browser_executor,
                        controller, etc.).
            session:    The current TaskSession (mutable; handler may update context).
            phase:      The current TaskPhase (mutable; handler may set phase fields like
                        course_url, assignment_url, output_path before returning COMPLETED).

        Returns:
            PhaseResult describing what happened.
        """
        ...
