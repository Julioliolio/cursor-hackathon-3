"""OPTIONAL persistence hook — THE BACKEND OWNER WIRES THIS UP (e.g. Supabase).

By default the whole game is in-memory and nothing is saved; these functions are no-ops.
To persist scores / leaderboards / game history, set SUPABASE_URL + SUPABASE_KEY and
implement the two functions below. The server calls save_result() at the GRAND FINALE
(best-effort, wrapped in try/except), and /leaderboard returns get_leaderboard().

Wiring Supabase (suggested):
    pip install supabase
    # one-time SQL in Supabase:
    #   create table games (id bigint generated always as identity primary key,
    #     created_at timestamptz default now(), winner text, scores jsonb, rounds_played int);
"""
import os

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")


def enabled() -> bool:
    return bool(SUPABASE_URL and SUPABASE_KEY)


def save_result(payload: dict) -> bool:
    """Called at GRAND FINALE with {scores, winner, rounds_played}. No-op until wired.

    TODO(backend owner) — example Supabase implementation:
        from supabase import create_client
        sb = create_client(SUPABASE_URL, SUPABASE_KEY)
        sb.table("games").insert(payload).execute()
        return True
    """
    if not enabled():
        return False
    # >>> implement persistence here <<<
    return False


def get_leaderboard(limit: int = 10) -> list:
    """Return recent / top games for a leaderboard screen. No-op until wired.

    TODO(backend owner) — example:
        from supabase import create_client
        sb = create_client(SUPABASE_URL, SUPABASE_KEY)
        return sb.table("games").select("*").order("created_at", desc=True).limit(limit).execute().data
    """
    if not enabled():
        return []
    return []
