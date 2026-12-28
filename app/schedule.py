"""How long each plant goes between waterings, and which plants to check today."""

import math
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

MIN_INTERVALS = 3  # Below this, trust the plant's base watering frequency.
MAX_INTERVALS = 10  # Only look at recent history, so the estimate follows the plant.
DEFAULT_SPREAD = 0.25  # Share of the base frequency, used until there is history.
MAD_TO_SD = 1.4826  # Scales a median absolute deviation to a standard deviation.


@dataclass(frozen=True)
class Estimate:
    days: int
    spread: int  # Plausible days either side of `days`, at least 1.
    from_history: bool


@dataclass(frozen=True)
class QueueItem:
    plant_id: int
    nickname: str
    estimate: Estimate
    last_watered: date | None
    days_since: int | None

    @property
    def overdue(self) -> bool:
        """Past the end of the plausible window."""
        return self.days_since is not None and self.days_since > self.estimate.days + self.estimate.spread


def estimate_interval(watered: list[date], base_days: int) -> Estimate:
    """Estimate days between waterings.

    Median and median absolute deviation are used so that one odd gap, such as a
    holiday, does not distort the estimate.
    """
    days = sorted(set(watered))
    gaps = [(b - a).days for a, b in zip(days, days[1:])][-MAX_INTERVALS:]
    if len(gaps) < MIN_INTERVALS:
        return Estimate(base_days, max(1, math.ceil(base_days * DEFAULT_SPREAD)), False)
    middle = median(gaps)
    spread = MAD_TO_SD * median(abs(gap - middle) for gap in gaps)
    return Estimate(math.floor(middle + 0.5), max(1, math.ceil(spread)), True)


def next_check(last_watered: date, estimate: Estimate) -> date:
    """First day the plant could plausibly need water, never the day it was watered."""
    return last_watered + timedelta(days=max(1, estimate.days - estimate.spread))


def daily_queue(conn: sqlite3.Connection, today: date) -> list[QueueItem]:
    """Plants to check today, most overdue first.

    A plant stays in the queue until it is watered. A skip hides it for that day only.
    A plant that has never been watered is always in the queue.
    """
    watered: dict[int, list[date]] = {}
    skipped_today = set()
    for plant_id, action, day in conn.execute(
        "SELECT plant_id, action, occurred_on FROM active_events"
        " WHERE action IN ('water', 'skip') AND occurred_on <= ?",
        (today.isoformat(),),
    ):
        if action == "water":
            watered.setdefault(plant_id, []).append(date.fromisoformat(day))
        elif day == today.isoformat():
            skipped_today.add(plant_id)

    queue = []
    for plant_id, nickname, base_days in conn.execute(
        "SELECT id, nickname, water_every_days FROM plants WHERE archived_on IS NULL"
    ):
        if plant_id in skipped_today:
            continue
        history = watered.get(plant_id, [])
        estimate = estimate_interval(history, base_days)
        last = max(history, default=None)
        if last is None or today >= next_check(last, estimate):
            since = (today - last).days if last else None
            queue.append(QueueItem(plant_id, nickname, estimate, last, since))

    def urgency(item: QueueItem):
        ratio = math.inf if item.days_since is None else item.days_since / item.estimate.days
        return -ratio, item.nickname.lower()

    return sorted(queue, key=urgency)
