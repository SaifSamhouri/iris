"""
Task data models for autonomous execution.

Defines the core structures for task sessions, plans, phases, steps,
checkpoints, approvals, and status tracking.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class TaskStatus(Enum):
    """High-level task execution status."""
    PENDING = "pending"
    RUNNING = "running"
    PAUSED_APPROVAL = "paused_approval"
    PAUSED_2FA = "paused_2fa"
    PAUSED_CAPTCHA = "paused_captcha"
    PAUSED_PERMISSION = "paused_permission"
    PAUSED_INPUT = "paused_input"
    COMPLETE = "complete"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


class BackendType(Enum):
    """Execution backend for a phase or step."""
    PLAYWRIGHT = "playwright"
    NATIVE_UI = "native_ui"
    SCREEN_FALLBACK = "screen_fallback"
    HYBRID = "hybrid"


class RiskLevel(Enum):
    """Risk classification for actions."""
    SAFE = "safe"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class TaskPhase:
    """A high-level phase in a task plan."""
    phase_id: str
    objective: str
    success_criteria: str
    backend: BackendType = BackendType.PLAYWRIGHT
    risk_level: RiskLevel = RiskLevel.LOW
    requires_credentials: bool = False
    completed: bool = False
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    error: Optional[str] = None
    phase_type: str = "generic"
    platform: Optional[str] = None
    handler_key: Optional[str] = None
    course_name: Optional[str] = None
    course_url: Optional[str] = None
    assignment_name: Optional[str] = None
    assignment_url: Optional[str] = None
    local_path: Optional[str] = None
    queries: List[str] = field(default_factory=list)
    findings: List[Dict[str, Any]] = field(default_factory=list)
    max_sources: int = 5
    document_type: Optional[str] = None
    word_count_target: Optional[int] = None
    output_path: Optional[str] = None
    submission_url: Optional[str] = None
    submission_target: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskStep:
    """A single executable step within a phase."""
    step_id: str
    phase_id: str
    action: str
    target: str
    context: Dict[str, Any] = field(default_factory=dict)
    backend: BackendType = BackendType.PLAYWRIGHT
    risk_level: RiskLevel = RiskLevel.LOW
    requires_approval: bool = False
    executed: bool = False
    ok: bool = False
    result: Optional[str] = None
    error: Optional[str] = None
    retry_count: int = 0
    executed_at: Optional[float] = None


@dataclass
class TaskCheckpoint:
    """A checkpoint capturing task state at a point in time."""
    checkpoint_id: str
    phase_id: str
    step_id: Optional[str]
    observation_summary: str
    status: TaskStatus
    message: str
    timestamp: float = field(default_factory=time.time)


@dataclass
class PendingApproval:
    """An action waiting for user approval."""
    approval_id: str
    action_description: str
    risk_level: RiskLevel
    context: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    approved: Optional[bool] = None
    user_note: Optional[str] = None


@dataclass
class TaskPlan:
    """Complete hierarchical plan for a task."""
    phases: List[TaskPhase] = field(default_factory=list)
    current_phase_index: int = 0
    created_at: float = field(default_factory=time.time)

    def current_phase(self) -> Optional[TaskPhase]:
        if 0 <= self.current_phase_index < len(self.phases):
            return self.phases[self.current_phase_index]
        return None

    def advance_phase(self) -> bool:
        """Move to the next phase. Returns True if advanced, False if no more phases."""
        if self.current_phase_index < len(self.phases) - 1:
            self.current_phase_index += 1
            return True
        return False

    def is_complete(self) -> bool:
        """Check if all phases are completed."""
        return all(phase.completed for phase in self.phases)


@dataclass
class TaskSession:
    """
    A persistent autonomous task session.
    
    Represents a single high-level goal that may span multiple turns,
    restarts, and execution windows.
    """
    session_id: str
    goal: str
    normalized_goal: str
    target_sites: List[str] = field(default_factory=list)
    target_apps: List[str] = field(default_factory=list)
    plan: Optional[TaskPlan] = None
    status: TaskStatus = TaskStatus.PENDING
    steps: List[TaskStep] = field(default_factory=list)
    checkpoints: List[TaskCheckpoint] = field(default_factory=list)
    pending_approval: Optional[PendingApproval] = None
    created_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    last_active_at: float = field(default_factory=time.time)
    timeout_seconds: float = 300.0  # 5 minutes default
    max_steps: int = 50
    current_step_count: int = 0
    blocker_message: Optional[str] = None
    error_message: Optional[str] = None
    context: Dict[str, Any] = field(default_factory=dict)
    academic_platform: Optional[str] = None

    def elapsed_seconds(self) -> float:
        """Total elapsed time since task creation."""
        return time.time() - self.created_at

    def active_seconds(self) -> float:
        """Time since task was last active."""
        return time.time() - self.last_active_at

    def is_timed_out(self) -> bool:
        """Check if task has exceeded its timeout."""
        if self.status == TaskStatus.RUNNING:
            return self.active_seconds() > self.timeout_seconds
        return False

    def is_step_budget_exhausted(self) -> bool:
        """Check if task has used all allowed steps."""
        return self.current_step_count >= self.max_steps

    def add_checkpoint(self, phase_id: str, step_id: Optional[str], 
                      observation: str, status: TaskStatus, message: str) -> TaskCheckpoint:
        """Add a new checkpoint to the session."""
        checkpoint = TaskCheckpoint(
            checkpoint_id=f"cp_{len(self.checkpoints)}",
            phase_id=phase_id,
            step_id=step_id,
            observation_summary=observation,
            status=status,
            message=message,
        )
        self.checkpoints.append(checkpoint)
        self.last_active_at = time.time()
        return checkpoint

    def last_checkpoint(self) -> Optional[TaskCheckpoint]:
        """Get the most recent checkpoint."""
        return self.checkpoints[-1] if self.checkpoints else None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize session to dict for persistence."""
        return {
            "session_id": self.session_id,
            "goal": self.goal,
            "normalized_goal": self.normalized_goal,
            "target_sites": self.target_sites,
            "target_apps": self.target_apps,
            "plan": {
                "phases": [
                    {
                        "phase_id": p.phase_id,
                        "objective": p.objective,
                        "success_criteria": p.success_criteria,
                        "backend": p.backend.value,
                        "risk_level": p.risk_level.value,
                        "requires_credentials": p.requires_credentials,
                        "completed": p.completed,
                        "started_at": p.started_at,
                        "completed_at": p.completed_at,
                        "error": p.error,
                        "phase_type": p.phase_type,
                        "platform": p.platform,
                        "handler_key": p.handler_key,
                        "course_name": p.course_name,
                        "course_url": p.course_url,
                        "assignment_name": p.assignment_name,
                        "assignment_url": p.assignment_url,
                        "local_path": p.local_path,
                        "queries": p.queries,
                        "findings": p.findings,
                        "max_sources": p.max_sources,
                        "document_type": p.document_type,
                        "word_count_target": p.word_count_target,
                        "output_path": p.output_path,
                        "submission_url": p.submission_url,
                        "submission_target": p.submission_target,
                        "metadata": p.metadata,
                    }
                    for p in (self.plan.phases if self.plan else [])
                ],
                "current_phase_index": self.plan.current_phase_index if self.plan else 0,
                "created_at": self.plan.created_at if self.plan else self.created_at,
            } if self.plan else None,
            "status": self.status.value,
            "steps": [
                {
                    "step_id": s.step_id,
                    "phase_id": s.phase_id,
                    "action": s.action,
                    "target": s.target,
                    "context": s.context,
                    "backend": s.backend.value,
                    "risk_level": s.risk_level.value,
                    "requires_approval": s.requires_approval,
                    "executed": s.executed,
                    "ok": s.ok,
                    "result": s.result,
                    "error": s.error,
                    "retry_count": s.retry_count,
                    "executed_at": s.executed_at,
                }
                for s in self.steps
            ],
            "checkpoints": [
                {
                    "checkpoint_id": c.checkpoint_id,
                    "phase_id": c.phase_id,
                    "step_id": c.step_id,
                    "observation_summary": c.observation_summary,
                    "status": c.status.value,
                    "message": c.message,
                    "timestamp": c.timestamp,
                }
                for c in self.checkpoints
            ],
            "pending_approval": {
                "approval_id": self.pending_approval.approval_id,
                "action_description": self.pending_approval.action_description,
                "risk_level": self.pending_approval.risk_level.value,
                "context": self.pending_approval.context,
                "created_at": self.pending_approval.created_at,
                "approved": self.pending_approval.approved,
                "user_note": self.pending_approval.user_note,
            } if self.pending_approval else None,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "last_active_at": self.last_active_at,
            "timeout_seconds": self.timeout_seconds,
            "max_steps": self.max_steps,
            "current_step_count": self.current_step_count,
            "blocker_message": self.blocker_message,
            "error_message": self.error_message,
            "context": self.context,
            "academic_platform": self.academic_platform,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> TaskSession:
        """Deserialize session from dict."""
        plan_data = data.get("plan")
        plan = None
        if plan_data:
            phases = [
                TaskPhase(
                    phase_id=p["phase_id"],
                    objective=p["objective"],
                    success_criteria=p["success_criteria"],
                    backend=BackendType(p["backend"]),
                    risk_level=RiskLevel(p["risk_level"]),
                    requires_credentials=p["requires_credentials"],
                    completed=p["completed"],
                    started_at=p.get("started_at"),
                    completed_at=p.get("completed_at"),
                    error=p.get("error"),
                    phase_type=p.get("phase_type", "generic"),
                    platform=p.get("platform"),
                    handler_key=p.get("handler_key"),
                    course_name=p.get("course_name"),
                    course_url=p.get("course_url"),
                    assignment_name=p.get("assignment_name"),
                    assignment_url=p.get("assignment_url"),
                    local_path=p.get("local_path"),
                    queries=p.get("queries", []),
                    findings=p.get("findings", []),
                    max_sources=p.get("max_sources", 5),
                    document_type=p.get("document_type"),
                    word_count_target=p.get("word_count_target"),
                    output_path=p.get("output_path"),
                    submission_url=p.get("submission_url"),
                    submission_target=p.get("submission_target"),
                    metadata=p.get("metadata", {}),
                )
                for p in plan_data["phases"]
            ]
            plan = TaskPlan(
                phases=phases,
                current_phase_index=plan_data["current_phase_index"],
                created_at=plan_data["created_at"],
            )

        steps = [
            TaskStep(
                step_id=s["step_id"],
                phase_id=s["phase_id"],
                action=s["action"],
                target=s["target"],
                context=s.get("context", {}),
                backend=BackendType(s["backend"]),
                risk_level=RiskLevel(s["risk_level"]),
                requires_approval=s["requires_approval"],
                executed=s["executed"],
                ok=s["ok"],
                result=s.get("result"),
                error=s.get("error"),
                retry_count=s.get("retry_count", 0),
                executed_at=s.get("executed_at"),
            )
            for s in data.get("steps", [])
        ]

        checkpoints = [
            TaskCheckpoint(
                checkpoint_id=c["checkpoint_id"],
                phase_id=c["phase_id"],
                step_id=c.get("step_id"),
                observation_summary=c["observation_summary"],
                status=TaskStatus(c["status"]),
                message=c["message"],
                timestamp=c["timestamp"],
            )
            for c in data.get("checkpoints", [])
        ]

        approval_data = data.get("pending_approval")
        pending_approval = None
        if approval_data:
            pending_approval = PendingApproval(
                approval_id=approval_data["approval_id"],
                action_description=approval_data["action_description"],
                risk_level=RiskLevel(approval_data["risk_level"]),
                context=approval_data.get("context", {}),
                created_at=approval_data["created_at"],
                approved=approval_data.get("approved"),
                user_note=approval_data.get("user_note"),
            )

        return cls(
            session_id=data["session_id"],
            goal=data["goal"],
            normalized_goal=data["normalized_goal"],
            target_sites=data.get("target_sites", []),
            target_apps=data.get("target_apps", []),
            plan=plan,
            status=TaskStatus(data["status"]),
            steps=steps,
            checkpoints=checkpoints,
            pending_approval=pending_approval,
            created_at=data["created_at"],
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
            last_active_at=data.get("last_active_at", data["created_at"]),
            timeout_seconds=data.get("timeout_seconds", 300.0),
            max_steps=data.get("max_steps", 50),
            current_step_count=data.get("current_step_count", 0),
            blocker_message=data.get("blocker_message"),
            error_message=data.get("error_message"),
            context=data.get("context", {}),
            academic_platform=data.get("academic_platform"),
        )
