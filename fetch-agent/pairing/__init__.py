"""Sender -> town-code pairing bindings for the Fetch.ai agent.

v1: in-memory store (hosted agents reset globals between invocations).
The agent never logs or echoes full codes.
"""

from pairing.binding import Binding
from pairing.store import PairingStore

PAIRINGS = PairingStore()

__all__ = ["Binding", "PairingStore", "PAIRINGS"]
