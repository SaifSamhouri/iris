"""
Task context — compact prompt blocks for active task state.

Generates concise context strings to inject into LLM prompts when a task is active.
"""

from typing import Optional

from autonomy.task_models import TaskSession, TaskStatus


def build_active_task_context(session: TaskSession) -> str:
    """
    Build a compact context block for an active task.
    
    Args:
        session: Active task session
    
    Returns:
        Formatted context string for LLM prompt injection
    """
    if not session or session.status not in (
        TaskStatus.RUNNING,
        TaskStatus.PAUSED_APPROVAL,
        TaskStatus.PAUSED_2FA,
        TaskStatus.PAUSED_CAPTCHA,
        TaskStatus.PAUSED_PERMISSION,
        TaskStatus.PAUSED_INPUT,
    ):
        return ""
    
    lines = [f"ACTIVE TASK: {session.goal}"]
    
    # Current phase
    if session.plan and session.plan.current_phase():
        phase = session.plan.current_phase()
        lines.append(f"Current phase: {phase.objective}")
    
    # Status and blocker
    if session.status != TaskStatus.RUNNING:
        lines.append(f"Status: {session.status.value}")
    
    if session.blocker_message:
        lines.append(f"Blocker: {session.blocker_message}")
    
    # Pending approval
    if session.pending_approval:
        lines.append(
            f"Pending approval: {session.pending_approval.action_description} "
            f"(risk: {session.pending_approval.risk_level.value})"
        )
    
    # Last checkpoint
    last_cp = session.last_checkpoint()
    if last_cp:
        lines.append(f"Last checkpoint: {last_cp.message}")
    
    # Progress
    lines.append(f"Progress: {session.current_step_count}/{session.max_steps} steps")
    
    return "\n".join(lines)


def build_task_resume_hint(session: TaskSession) -> Optional[str]:
    """
    Build a hint for how to resume a paused task.
    
    Args:
        session: Paused task session
    
    Returns:
        Resume hint string or None
    """
    if not session:
        return None
    
    if session.status == TaskStatus.PAUSED_APPROVAL:
        return "Say 'yes' or 'approve' to continue, or 'no' to cancel."
    
    if session.status == TaskStatus.PAUSED_2FA:
        return "Provide the 2FA code to continue."
    
    if session.status == TaskStatus.PAUSED_CAPTCHA:
        return "Complete the CAPTCHA manually, then say 'continue' or 'done'."
    
    if session.status == TaskStatus.PAUSED_PERMISSION:
        return "Grant the required permission, then say 'continue' or 'try again'."
    
    if session.status == TaskStatus.PAUSED_INPUT:
        return "Provide the requested information to continue."
    
    return None


def format_task_status_summary(session: TaskSession) -> str:
    """
    Format a detailed task status summary for display to the user.
    
    Args:
        session: Task session
    
    Returns:
        Formatted status summary
    """
    lines = [
        f"**Task**: {session.goal}",
        f"**Status**: {session.status.value}",
    ]
    
    if session.plan and session.plan.current_phase():
        phase = session.plan.current_phase()
        total_phases = len(session.plan.phases)
        current_idx = session.plan.current_phase_index + 1
        lines.append(f"**Phase**: {current_idx}/{total_phases} — {phase.objective}")
    
    lines.append(f"**Steps**: {session.current_step_count}/{session.max_steps}")
    
    if session.blocker_message:
        lines.append(f"**Blocker**: {session.blocker_message}")
    
    if session.error_message:
        lines.append(f"**Error**: {session.error_message}")
    
    if session.pending_approval:
        lines.append(
            f"**Pending approval**: {session.pending_approval.action_description}\n"
            f"  Risk level: {session.pending_approval.risk_level.value}"
        )
        hint = build_task_resume_hint(session)
        if hint:
            lines.append(f"  {hint}")
    
    last_cp = session.last_checkpoint()
    if last_cp:
        lines.append(f"**Last checkpoint**: {last_cp.message}")
    
    elapsed = session.elapsed_seconds()
    if session.status == TaskStatus.RUNNING:
        timeout_remaining = session.timeout_seconds - session.active_seconds()
        lines.append(f"**Time**: {elapsed:.0f}s elapsed | {timeout_remaining:.0f}s until timeout")
    else:
        lines.append(f"**Time**: {elapsed:.0f}s elapsed")
    
    return "\n".join(lines)
