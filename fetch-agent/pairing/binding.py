"""Immutable sender -> town binding."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Binding:
    code: str
    town_name: str
    day: int
    founded: bool
    remaining_tokens: int = 20_000
