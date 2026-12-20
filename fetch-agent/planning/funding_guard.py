"""Flat-credit stall guard: detect an economy that cannot fund the wish."""

from typing import Any


class FundingGuard:
    FLAT_DAY_LIMIT = 4  # consecutive credit-flat day advances before stalling

    def __init__(self) -> None:
        self._credit_day: int | None = None
        self._credit_credits: int | None = None
        self._flat_days = 0

    def observe(self, day: int, credits: int) -> int:
        """Record an observation; return consecutive flat-credit days."""
        if self._credit_day is not None and day > self._credit_day:
            if credits <= (self._credit_credits or 0):
                self._flat_days += 1
            else:
                self._flat_days = 0
        self._credit_day, self._credit_credits = day, credits
        return self._flat_days

    @property
    def stalled(self) -> bool:
        return self._flat_days >= self.FLAT_DAY_LIMIT

    @property
    def flat_days(self) -> int:
        return self._flat_days
