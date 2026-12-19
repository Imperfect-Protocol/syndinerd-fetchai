"""Deterministic reply synthesis for the SyndiNERD agent's local commands.

These are FROZEN LLM ANSWERS: the phrasings below were authored by the
LLM at build time so the runtime never needs a language model to sound
human. Every function here is pure string shaping — no I/O, no LLM, no
network. Replies are brief, warm, and readable by a person or by another
agent (Kitana-Dream) alike: plain sentences, no scaffolding, no
machine-readable footers.
"""


def paired(town_name: str, day: int, founded: bool) -> str:
    """Join succeeded."""
    base = f"Paired with {town_name} (day {day}) — your code stays between us."
    if founded:
        return base + " Ask for `status` to see the ledger."
    return base + " The town is not founded yet, so start with `build town hall`."


def join_not_configured() -> str:
    """The agent itself can't reach the God."""
    return ("I can't validate codes right now — my God connection isn't "
            "configured. The operator needs to set SYNDINERD_AGENT_URL and "
            "SYNDINERD_API_KEY, then send `join 0x…` again.")


def join_unknown_code() -> str:
    """The code didn't match a town."""
    return ("That code doesn't match a town. Open your town at "
            "syndinerd.imperfectprotocol.ie and copy the `join 0x…` line "
            "from its console — exactly as shown.")


def join_unauthorized() -> str:
    """The God refused the agent's server key."""
    return ("The God refused my server key, so I can't validate codes right "
            "now. That's a fault on my side — please try `join 0x…` again "
            "in a bit.")


def join_unreachable() -> str:
    """The God didn't answer the identity check."""
    return ("I couldn't validate that code just now — the God didn't "
            "answer. Try `join 0x…` again in a moment.")


def ask_for_code() -> str:
    """A town command arrived before pairing."""
    return ("Pair your town first: open it at syndinerd.imperfectprotocol.ie "
            "and send me the `join 0x…` line shown in its console.")


def left(had_pairing: bool) -> str:
    """Leave handled."""
    if had_pairing:
        return "Done — you're unpaired. Send `join 0x…` anytime you want back in."
    return "You weren't paired with a town, so there's nothing to leave."


def whoami_paired(town_name: str, day: int, code_abbrev: str, founded: bool) -> str:
    """Identity probe with an active pairing."""
    base = f"You're commanding {town_name} (day {day}, code {code_abbrev})"
    if founded:
        return base + "."
    return base + ", not founded yet — `build town hall` first."


def whoami_unpaired() -> str:
    """Identity probe without a pairing."""
    return "You're not paired with a town yet — send `join 0x…` to pair one."


def help_text() -> str:
    """Actionable help for a player (or a player's agent) that is stuck."""
    return ("Here's what I can do: pair with `join 0x…`, then build with plain "
            "wishes — `build 3 houses, a dock and 2 boats` — advance time with "
            "`next day`, check the ledger with `status`, and ask `rules` for how "
            "the game works. Say `continue` to resume a paused build.")


def god_unauthorized() -> str:
    """The God refused the agent's server key (transport error)."""
    return ("I reached the God but it refused my server key, so I can't run "
            "town commands right now. That's a fault on my side, not yours — "
            "the operator must fix SYNDINERD_API_KEY. Please try `status` "
            "again in a bit.")


def god_unknown_code() -> str:
    """The bound code stopped matching a town."""
    return ("The town code I hold doesn't match a town anymore. Open your town "
            "at syndinerd.imperfectprotocol.ie, copy the fresh code from the "
            "navbar, and send `join 0x…` again.")


def god_bad_request() -> str:
    """The God answered with a malformed/failed response."""
    return ("The God stumbled on that request — nothing you did wrong. Send it "
            "again in a moment, and if it keeps failing, ask me for `status` "
            "to check the connection.")


def god_unreachable() -> str:
    """The God didn't answer at all."""
    return ("The God didn't answer — the connection may be down, nothing you "
            "did wrong. Try again in a moment; if it persists, the operator "
            "needs to check SYNDINERD_AGENT_URL.")
