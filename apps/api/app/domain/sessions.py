"""Pure admission policy; database transactions serialize its inputs."""

ACTIVE_CALL_STATUSES: tuple[str, ...] = ("starting", "active")


def call_is_live(status: str, expires_at: str, now: str, *, statuses: tuple[str, ...] = ACTIVE_CALL_STATUSES) -> bool:
    """True while a voice session may still write for its conversation."""
    return status in statuses and expires_at > now


def admission_error(active_owner_ids: tuple[str, ...], owner_id: str, *, max_calls: int = 0) -> str | None:
    """One call per owner always; ``max_calls`` caps calls across all owners, and 0 means no such cap."""
    if owner_id in active_owner_ids or (max_calls > 0 and len(active_owner_ids) >= max_calls):
        return "CALL_LIMIT_REACHED"
    return None
