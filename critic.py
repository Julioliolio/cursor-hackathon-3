"""Act 2 art critic — judges the RECREATE rounds.

Two calls per round (one per team): the original artwork + that team's frozen snapshot
-> {score 0-100, one cutting sentence}. Higher score wins the round. Separate calls keep
it simple/robust and let the display reveal each roast one at a time for drama.

Key: ANTHROPIC_API_KEY (env or repo-root .env, shared with judge.py).
Model: JUDGE_MODEL env (default below). Any failure -> canned line + a plausible score,
so the show never stalls.
"""
import base64
import json
import os
import random

from judge import _load_key  # reuse the same env/.env key loader

DEFAULT_MODEL = os.environ.get("JUDGE_MODEL", "claude-3-5-sonnet-latest")

SYSTEM = (
    "You are a pompous, deadpan art critic judging a party game where teams physically "
    "recreate famous artworks with their bodies. You'll see the original artwork, then a "
    "team's live recreation. Score faithfulness 0-100 - harsh but fair - and deliver ONE "
    'witty, cutting sentence. Respond ONLY as JSON: {"score": <int>, "critique": '
    '"<one sentence>"}. No preamble, no markdown.'
)

_CANNED = [
    "A heroic misunderstanding of the source material.",
    "The old masters wept; not, I think, with joy.",
    "Bold. Wrong, but bold.",
    "I see the ambition. I regret to say I do not see the art.",
    "Technically, humans were present. That is the kindest observation available to me.",
    "An interpretation so loose it has filed for divorce from the original.",
    "The composition suggests a fire drill more than a masterpiece.",
    "I have notes. They are mostly screaming.",
]


def _img_block(data: bytes):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                        "data": base64.standard_b64encode(data).decode()}}


def critique_team(artwork_bytes, snapshot_jpeg, client=None):
    if not snapshot_jpeg:
        return {"score": 0, "critique": "An empty stage. Avant-garde, or absent? The latter.", "source": "canned"}
    key = _load_key()
    if not key:
        return {"score": random.randint(35, 78), "critique": random.choice(_CANNED), "source": "canned"}
    try:
        from anthropic import Anthropic
        client = client or Anthropic(api_key=key)
        msg = client.messages.create(
            model=DEFAULT_MODEL, max_tokens=200, system=SYSTEM,
            messages=[{"role": "user", "content": [
                _img_block(artwork_bytes),
                _img_block(snapshot_jpeg),
                {"type": "text", "text": "Original first, recreation second. Judge it."},
            ]}],
        )
        raw = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            raw = raw[raw.find("{"):]
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        score = int(max(0, min(100, int(data.get("score", 50)))))
        crit = str(data.get("critique", "")).strip() or random.choice(_CANNED)
        return {"score": score, "critique": crit, "source": "claude"}
    except Exception as e:
        print(f"[critic] call failed ({type(e).__name__}: {e}) -> canned")
        return {"score": random.randint(35, 78), "critique": random.choice(_CANNED), "source": "canned"}


def critique_round(artwork_path, team_jpegs):
    """artwork_path: file path to the original. team_jpegs: {team_id: frozen jpeg bytes}.
    Returns {verdicts:{t:str}, scores:{t:int}, winner:t|'TIE'|None, source}."""
    team_ids = list(team_jpegs.keys())
    try:
        artwork_bytes = open(artwork_path, "rb").read()
    except Exception as e:
        print("[critic] cannot read artwork:", e)
        artwork_bytes = b""

    client = None
    key = _load_key()
    if key:
        try:
            from anthropic import Anthropic
            client = Anthropic(api_key=key)
        except Exception:
            client = None

    results = {t: critique_team(artwork_bytes, team_jpegs[t], client) for t in team_ids}
    scores = {t: results[t]["score"] for t in team_ids}
    verdicts = {t: f'{results[t]["score"]}/100 — {results[t]["critique"]}' for t in team_ids}
    winner = None
    if team_ids:
        top = max(scores.values())
        leaders = [t for t in team_ids if scores[t] == top]
        winner = leaders[0] if len(leaders) == 1 else "TIE"
    source = "claude" if any(r["source"] == "claude" for r in results.values()) else "canned"
    return {"verdicts": verdicts, "scores": scores, "winner": winner, "source": source}
