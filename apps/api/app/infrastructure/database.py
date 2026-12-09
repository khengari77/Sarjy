from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.domain.contracts import SCOPE_GLOBAL

EMBEDDING_DIMENSIONS = 1536
# Postgres uses pgvector; SQLite keeps a JSON placeholder so local dev and CI
# exercise the same ORM without the extension.
EMBEDDING_TYPE = Vector(EMBEDDING_DIMENSIONS).with_variant(JSON(), "sqlite")


def now():
    return datetime.now(UTC).isoformat()


class Base(DeclarativeBase):
    pass


class MemoryCaptureDecision(Base):
    """Durable consent and clarification state for one proposal revision."""

    __tablename__ = "memory_capture_decisions"
    # Room for the prefixed keys ("memobs:<turn uuid>" is 43 characters), the same width as request_key.
    confirmation_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(32))
    target_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    target_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    lease_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    lease_expires_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40))
    expires_at: Mapped[str] = mapped_column(String(40))


class Identity(Base):
    __tablename__ = "identities"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[str] = mapped_column(String(40))


class Account(Base):
    """One durable person: a provider user id mapped to exactly one identity."""

    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    auth_user_id: Mapped[str] = mapped_column(String(64), unique=True)
    identity_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), unique=True)
    created_at: Mapped[str] = mapped_column(String(40))
    disabled_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class AccountSession(Base):
    __tablename__ = "account_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    created_at: Mapped[str] = mapped_column(String(40))
    expires_at: Mapped[str] = mapped_column(String(40))
    revoked_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class AccountAttemptWindow(Base):
    """Attempts per keyed digest (never a raw address or email) and fixed window."""

    __tablename__ = "account_attempt_windows"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[str] = mapped_column(String(40), primary_key=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    title: Mapped[str] = mapped_column(String(120), default="New conversation")
    revision: Mapped[int] = mapped_column(Integer, default=0)
    memory_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    deleted_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class Turn(Base):
    __tablename__ = "turns"
    __table_args__ = (
        UniqueConstraint("conversation_id", "request_id"),
        Index("ix_turns_conversation_status_created", "conversation_id", "status", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    request_id: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="completed")
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class VoiceSession(Base):
    __tablename__ = "voice_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    room_name: Mapped[str] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(20), default="starting")
    expires_at: Mapped[str] = mapped_column(String(40))
    pipeline: Mapped[dict] = mapped_column(JSON)
    room_cleanup_completed_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class SessionGate(Base):
    __tablename__ = "session_gate"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    marker: Mapped[int] = mapped_column(Integer, default=1)


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (Index("ix_tool_calls_turn_state", "turn_id", "state"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    turn_id: Mapped[str] = mapped_column(ForeignKey("turns.id"), index=True)
    # Stable operation identity: one model tool call maps to exactly one row.
    request_id: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(50))
    state: Mapped[str] = mapped_column(String(20), default="completed", server_default="completed", index=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    arguments_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class DevelopmentBudget(Base):
    __tablename__ = "development_budgets"
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), primary_key=True)
    reserved_units: Mapped[int] = mapped_column(Integer, default=0)


class UsageWindow(Base):
    """One rolling usage window per owner; times are epoch seconds so the rollover compares numbers on any database."""

    __tablename__ = "usage_windows"
    owner_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    window_started_at: Mapped[int] = mapped_column(BigInteger)
    tokens_used: Mapped[int] = mapped_column(BigInteger, default=0)


class Memory(Base):
    __tablename__ = "memories"
    __table_args__ = (
        UniqueConstraint("owner_id", "request_key"),
        Index("ix_memories_owner_subject_status", "owner_id", "subject", "status"),
        Index("ix_memories_owner_status_updated", "owner_id", "status", "updated_at", "id"),
    )
    supersedes_id: Mapped[str | None] = mapped_column(ForeignKey("memories.id"), nullable=True, index=True)
    request_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    subject: Mapped[str | None] = mapped_column(String(120), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    # About 1,500 numbers per row that only semantic search reads (#81); ``undefer`` it there.
    embedding: Mapped[list | None] = mapped_column(EMBEDDING_TYPE, nullable=True, deferred=True)
    embedding_model: Mapped[str] = mapped_column(String(60), default="text-embedding-3-small")
    source_turn_id: Mapped[str | None] = mapped_column(ForeignKey("turns.id"), index=True, nullable=True)
    source_conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    scope: Mapped[str] = mapped_column(String(12), default=SCOPE_GLOBAL, server_default=SCOPE_GLOBAL)
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    updated_at: Mapped[str] = mapped_column(String(40), default=now)


class MemoryTerm(Base):
    """Derived lexical terms of one memory (issue #317); the composite primary key is the unique (memory_id, term)."""

    __tablename__ = "memory_terms"
    __table_args__ = (Index("ix_memory_terms_owner_term", "owner_id", "term"),)
    memory_id: Mapped[str] = mapped_column(String(36), ForeignKey("memories.id"), primary_key=True)
    term: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(64), ForeignKey("identities.id"))


class MemoryWriteRequest(Base):
    __tablename__ = "memory_write_requests"
    __table_args__ = (UniqueConstraint("owner_id", "request_key", name="uq_memory_write_owner_request"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"))
    request_key: Mapped[str] = mapped_column(String(100))
    fingerprint: Mapped[str] = mapped_column(String(64))
    scope: Mapped[str] = mapped_column(String(12), default=SCOPE_GLOBAL, server_default=SCOPE_GLOBAL)
    state: Mapped[str] = mapped_column(String(20))
    embedding: Mapped[list | None] = mapped_column(JSON, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    updated_at: Mapped[str] = mapped_column(String(40), default=now)


class ContextRevision(Base):
    __tablename__ = "context_revisions"
    __table_args__ = (UniqueConstraint("conversation_id", "revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[str] = mapped_column(ForeignKey("identities.id"))
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class ContextOperation(Base):
    __tablename__ = "context_operations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    command_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    revision_before: Mapped[int | None] = mapped_column(Integer, nullable=True)
    revision_after: Mapped[int | None] = mapped_column(Integer, nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True)
    outcome: Mapped[str] = mapped_column(String(20), default="pending")
    lease_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    lease_expires_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class ContextExclusion(Base):
    __tablename__ = "context_exclusions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    memory_id: Mapped[str] = mapped_column(ForeignKey("memories.id"), index=True)
    operation_id: Mapped[str] = mapped_column(ForeignKey("context_operations.id"), index=True)
    scope: Mapped[str] = mapped_column(String(20), default="conversation")
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class ContextSnapshot(Base):
    __tablename__ = "context_snapshots"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    turn_id: Mapped[str] = mapped_column(ForeignKey("turns.id"), unique=True, index=True)
    revision: Mapped[int] = mapped_column(Integer)
    canonical_messages: Mapped[list] = mapped_column(JSON)
    manifest: Mapped[dict] = mapped_column(JSON)
    pipeline_config: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class TurnMetric(Base):
    __tablename__ = "turn_metrics"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    turn_id: Mapped[str] = mapped_column(ForeignKey("turns.id"), unique=True, index=True)
    stt_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    eot_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    llm_ttft_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tts_ttfb_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ttfa_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    usage: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class UserSetting(Base):
    __tablename__ = "user_settings"
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), primary_key=True)
    speaking_speed: Mapped[float] = mapped_column(Float, default=1.0)
    captions_visible: Mapped[bool] = mapped_column(Boolean, default=True)
    approved_voice_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    response_preference: Mapped[str] = mapped_column(String(20), default="automatic")
    memory_mode: Mapped[str] = mapped_column(String(10), default="auto", server_default="auto")
    # A wheel-of-emotions speaking tone (app.domain.emotion_wheel.Tone); null is Sarjy's own character.
    tone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    revision: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[str] = mapped_column(String(40), default=now)
    # Set once the full spoken introduction finished playing uninterrupted. Not a user
    # setting: it never bumps ``revision`` and is not part of UserSettings.
    intro_seen_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # First-run "Get started" checklist (not user settings either: they never bump ``revision``).
    onboarding_steps: Mapped[list | None] = mapped_column(JSON, nullable=True)
    onboarding_done_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    onboarding_skipped_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class WordlePuzzle(Base):
    """One stored answer per calendar date.

    A row is inserted as a short-lived claim (``answer`` is null) before the
    outbound fetch.  The primary key on ``puzzle_date`` plus the claim columns
    guarantee that concurrent requests make at most one source call.
    """

    __tablename__ = "wordle_puzzles"
    puzzle_date: Mapped[str] = mapped_column(String(10), primary_key=True)
    answer: Mapped[str | None] = mapped_column(String(5), nullable=True)
    source: Mapped[str] = mapped_column(String(200))
    fetched_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claim_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    claim_expires_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    retry_after: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_failure: Mapped[str | None] = mapped_column(String(80), nullable=True)
    last_attempt_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


# One daily game per owner and puzzle date, and at most one random round in progress per owner (0029).
WORDLE_DAILY_WHERE = text("kind = 'daily'")
WORDLE_OPEN_ROUND_WHERE = text("kind = 'random' AND status = 'in_progress'")


class WordleGame(Base):
    __tablename__ = "wordle_games"
    __table_args__ = (
        Index(
            "uq_wordle_games_owner_daily",
            "owner_id",
            "puzzle_date",
            unique=True,
            sqlite_where=WORDLE_DAILY_WHERE,
            postgresql_where=WORDLE_DAILY_WHERE,
        ),
        Index(
            "uq_wordle_games_owner_open_round",
            "owner_id",
            unique=True,
            sqlite_where=WORDLE_OPEN_ROUND_WHERE,
            postgresql_where=WORDLE_OPEN_ROUND_WHERE,
        ),
        Index("ix_wordle_games_owner_status", "owner_id", "status"),
        Index("ix_wordle_games_puzzle_date", "puzzle_date"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"))
    # The daily puzzle's date; a random round keeps the date of the daily it was started beside.
    puzzle_date: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="in_progress")
    kind: Mapped[str] = mapped_column(String(10), default="daily", server_default="daily")
    # A random round's own answer (never sent while the round is in progress); NULL for a daily game.
    answer: Mapped[str | None] = mapped_column(String(5), nullable=True)
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    updated_at: Mapped[str] = mapped_column(String(40), default=now)


class WordleGuess(Base):
    __tablename__ = "wordle_guesses"
    __table_args__ = (
        UniqueConstraint("game_id", "attempt", name="uq_wordle_guesses_game_attempt"),
        # Idempotency is per owner: two owners may reuse a client-generated id.
        UniqueConstraint("owner_id", "request_id", name="uq_wordle_guesses_owner_request"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    game_id: Mapped[str] = mapped_column(ForeignKey("wordle_games.id"), index=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    attempt: Mapped[int] = mapped_column(Integer)
    word: Mapped[str] = mapped_column(String(5))
    marks: Mapped[list] = mapped_column(JSON)
    request_id: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class Lesson(Base):
    """One teach-me lesson in a conversation (``LESSONS_ENABLED``); at most one is active per conversation."""

    __tablename__ = "lessons"
    __table_args__ = (Index("ix_lessons_conversation_status", "conversation_id", "status"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"))
    topic: Mapped[str] = mapped_column(String(120))
    goal: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # app.domain.lessons.LessonPlan.as_json(); NULL until the map writer has written it.
    plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    steps_done: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="active")
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    updated_at: Mapped[str] = mapped_column(String(40), default=now)
    ended_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class LessonPoint(Base):
    """One lesson step the learner passed, scheduled for recall in a later call (``LESSONS_ENABLED``)."""

    __tablename__ = "lesson_points"
    __table_args__ = (
        UniqueConstraint("lesson_id", "step_index", name="uq_lesson_points_lesson_step"),
        Index("ix_lesson_points_owner_due", "owner_id", "due_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"))
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id"))
    step_index: Mapped[int] = mapped_column(Integer)
    topic: Mapped[str] = mapped_column(String(120))
    point: Mapped[str] = mapped_column(String(400))
    question: Mapped[str] = mapped_column(String(400))
    # Leitner box 1 to 4 (app.domain.lesson_reviews.REVIEW_DAYS); due_at is an ISO UTC instant.
    box: Mapped[int] = mapped_column(Integer, default=1)
    due_at: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[str] = mapped_column(String(40), default=now)
    updated_at: Mapped[str] = mapped_column(String(40), default=now)


class ReadinessHeartbeat(Base):
    """The one row /readyz replaces: a write that needs a new disk block fails on a full disk, a read does not."""

    __tablename__ = "readiness_heartbeat"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    checked_at: Mapped[str] = mapped_column(String(40))


class SettingRevision(Base):
    __tablename__ = "setting_revisions"
    __table_args__ = (UniqueConstraint("owner_id", "revision"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    settings: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), default=now)


class SettingWriteRequest(Base):
    """Owner-scoped replay record for settings writes; no conversation is needed."""

    __tablename__ = "setting_write_requests"
    __table_args__ = (UniqueConstraint("owner_id", "request_key", name="uq_setting_write_owner_request"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_id: Mapped[str] = mapped_column(ForeignKey("identities.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(100))
    fingerprint: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str] = mapped_column(String(40), default=now)
