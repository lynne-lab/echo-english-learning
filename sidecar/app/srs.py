from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any

from fsrs import Card, Rating, Scheduler, State

# 关闭 learning steps：新词评分后直接进入日级间隔，适合每日一次的复习流程。
scheduler = Scheduler(
    learning_steps=(),
    relearning_steps=(),
    enable_fuzzing=False,
    desired_retention=0.9,
)

RATING_NAMES = {1: "再来一次", 2: "有点难", 3: "记得", 4: "很简单"}
STATE_NAMES = {1: "learning", 2: "review", 3: "relearning"}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value)


def state_name(last_review: str | None, state: int) -> str:
    if last_review is None:
        return "new"
    return STATE_NAMES.get(int(state), "review")


def _study_day(now: datetime):
    local_now = now.astimezone()
    if local_now.hour < 4:
        return local_now.date() - timedelta(days=1)
    return local_now.date()


def _next_study_due(now: datetime) -> datetime:
    local_now = now.astimezone()
    due_day = _study_day(now) + timedelta(days=1)
    local_due = datetime.combine(due_day, time(4, 0), tzinfo=local_now.tzinfo)
    return local_due.astimezone(timezone.utc)


def normalize_due(
    now: datetime, due: datetime, rating: int | None = None
) -> datetime:
    """Turn FSRS day intervals into a local 04:00 due time.

    This makes a card due "tomorrow" available all day tomorrow instead of at
    the exact minute it was reviewed. "Again" is a minimum of the next study
    day: people practise once a day, so a card forgotten at 10am should not
    come back the same evening.
    """
    if rating == 1:
        minimum = _next_study_due(now)
        if due < minimum:
            due = minimum
    delta_days = (due - now).total_seconds() / 86400
    if delta_days < 0.99:
        return due
    interval_days = max(1, round(delta_days))
    local_now = now.astimezone()
    due_day = _study_day(now) + timedelta(days=interval_days)
    local_due = datetime.combine(due_day, time(4, 0), tzinfo=local_now.tzinfo)
    return local_due.astimezone(timezone.utc)


def _format_days(days: int) -> str:
    if days == 1:
        return "明天"
    if days == 2:
        return "后天"
    if days < 30:
        return f"{days} 天"
    if days < 365:
        return f"{days / 30:.1f} 个月"
    return f"{days / 365:.1f} 年"


def format_interval(now: datetime, due: datetime) -> str:
    local_now = now.astimezone()
    local_due = due.astimezone()
    # Normalised review times always land on 04:00, so count calendar days.
    # Rounding wall-clock hours made 1.5 and 2.5 days both read "2 天" even
    # when the schedule differed by a whole day.
    if local_due.hour == 4 and local_due.minute == 0 and local_due.second == 0:
        days = (local_due.date() - local_now.date()).days
        if days >= 1:
            return _format_days(days)
    seconds = max((due - now).total_seconds(), 0)
    if seconds < 3600:
        return f"{max(1, round(seconds / 60))} 分钟"
    if seconds < 86400:
        return f"{max(1, round(seconds / 3600))} 小时"
    return _format_days(max(1, round(seconds / 86400)))


def _card_from_row(row: Any, due_override: datetime | None = None) -> Card:
    state = State(int(row["state"]))
    return Card(
        card_id=int(row["card_id"]),
        state=state,
        step=row["step"],
        stability=row["stability"],
        difficulty=row["difficulty"],
        due=due_override or parse_dt(row["due"]),
        last_review=parse_dt(row["last_review"]),
    )


def _prepare_card(card: Card, now: datetime) -> Card:
    """Make due daily reviews use FSRS's long-term formula.

    FSRS switches to its short-term (same-day) formula whenever the integer
    number of days since the last review is 0. Learning steps are disabled
    here, so every interval is at least a day, but a card normalised to 04:00
    is often reviewed less than 24h after the previous session. The short-term
    formula barely moves stability, so Again/Hard/Good/Easy all collapse onto
    the one-day minimum. A due card is a long-term review: backdate
    ``last_review`` just over a day so the scheduler takes the long-term path.
    """
    if (
        card.state == State.Review
        and card.last_review is not None
        and card.due <= now
        and now - card.last_review < timedelta(days=1)
    ):
        card.last_review = now - timedelta(days=1, seconds=1)
    return card


def previews(row: Any, now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or now_utc()
    card = _prepare_card(_card_from_row(row), now)
    result: list[dict[str, Any]] = []
    for rating in (1, 2, 3, 4):
        next_card, _log = scheduler.review_card(
            card, Rating(rating), review_datetime=now
        )
        due = normalize_due(now, next_card.due, rating)
        result.append(
            {
                "rating": rating,
                "label": RATING_NAMES[rating],
                "interval": format_interval(now, due),
                "due": due.isoformat(),
            }
        )
    return result


def apply_review(
    row: Any,
    rating: int,
    duration_ms: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or now_utc()
    card = _prepare_card(_card_from_row(row), now)
    next_card, _log = scheduler.review_card(
        card,
        Rating(int(rating)),
        review_datetime=now,
        review_duration=duration_ms,
    )
    due = normalize_due(now, next_card.due, int(rating))
    interval_days = max(0.0, (due - now).total_seconds() / 86400)
    return {
        "state": int(next_card.state),
        "step": next_card.step,
        "stability": next_card.stability,
        "difficulty": next_card.difficulty,
        "due": due,
        "last_review": now,
        "interval_days": interval_days,
        "interval_label": format_interval(now, due),
        "state_name": state_name(now.isoformat(), int(next_card.state)),
    }


def next_due_label(due: str | None) -> str | None:
    if not due:
        return None
    parsed = parse_dt(due)
    if not parsed:
        return None
    return format_interval(now_utc(), parsed)
