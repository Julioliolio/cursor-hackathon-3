"""The Judge — rules the finale 'judge' rounds (SHOW ME REGRET, SHOW ME A BACKFLIP).

Freezes every team's current camera frame, sends them all to Claude in one vision
call, and asks for a deadpan-comic verdict per team plus a winner. If anything goes
wrong (no API key, network down, bad model name, malformed reply) it falls back to
canned dramatic lines so the show NEVER stops.

Key lookup order: ANTHROPIC_API_KEY env var  ->  ANTHROPIC_API_KEY in repo-root .env.
Override the model with JUDGE_MODEL (default below) if your account needs a newer one.
"""
import base64
import json
import os
import pathlib
import random

DEFAULT_MODEL = os.environ.get("JUDGE_MODEL", "claude-3-5-sonnet-latest")

_CANNED_VERDICTS = [
    "A bold attempt that will haunt this person for years. The committee is moved, but not convinced.",
    "I have seen courage. This was not it. And yet... I cannot look away.",
    "Technically a gesture. Spiritually, a cry for help. We respect the commitment.",
    "The energy is undeniable. The execution is a war crime against grace.",
    "This is exactly what your mother warned you about. Magnificent.",
    "Somewhere, a drama teacher just felt a single tear roll down their cheek.",
    "Raw. Unfiltered. Deeply concerning. Ten out of ten would be a lie, but I'm tempted.",
    "The void stared back, and the void was impressed against its better judgement.",
]


def _load_key():
    k = os.environ.get("ANTHROPIC_API_KEY")
    if k:
        return k.strip()
    here = pathlib.Path(__file__).resolve()
    for env_file in [here.parent / ".env", here.parents[1] / ".env"]:  # standalone vs launchpad layout
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                line = line.strip()
                if line.startswith("ANTHROPIC_API_KEY=") and not line.startswith("#"):
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if v:
                        return v
    return None


def _canned(prompt, team_ids):
    picks = random.sample(_CANNED_VERDICTS, k=min(len(team_ids), len(_CANNED_VERDICTS)))
    while len(picks) < len(team_ids):
        picks.append(random.choice(_CANNED_VERDICTS))
    verdicts = {tid: picks[i] for i, tid in enumerate(team_ids)}
    winner = random.choice(team_ids) if team_ids else None
    return {"verdicts": verdicts, "winner": winner, "source": "canned"}


def judge_round(prompt, team_jpegs, team_objects=None, prev_context=""):
    """prompt: e.g. 'SHOW ME REGRET'.
    team_jpegs: ordered dict {team_id: jpeg_bytes} of frozen frames.
    team_objects: optional {team_id: [detected_labels]} so Claude can reference reality.
    prev_context: optional one-liner about the previous round for callbacks.
    Returns {"verdicts": {team_id: str}, "winner": team_id|None, "source": "claude"|"canned"}.
    """
    team_ids = list(team_jpegs.keys())
    if not team_ids:
        return {"verdicts": {}, "winner": None, "source": "canned"}

    key = _load_key()
    if not key:
        print("[judge] no ANTHROPIC_API_KEY -> canned verdicts")
        return _canned(prompt, team_ids)

    try:
        from anthropic import Anthropic

        client = Anthropic(api_key=key)
        content = []
        demand = prompt.replace("SHOW ME", "").strip() or prompt
        intro = (
            f'You are THE JUDGE of a chaotic party game. The demand was: "{prompt}".\n'
            f"Each image below is one team's webcam frozen at the buzzer. Rule on whether "
            f'each team successfully embodied "{demand}".\n'
        )
        if prev_context:
            intro += f"Context from the previous round (use it for a callback if funny): {prev_context}\n"
        content.append({"type": "text", "text": intro})
        for tid in team_ids:
            objs = (team_objects or {}).get(tid) or []
            tag = f"TEAM {tid}"
            if objs:
                tag += f" (camera also literally contains: {', '.join(sorted(set(objs))[:6])})"
            content.append({"type": "text", "text": tag + ":"})
            b64 = base64.standard_b64encode(team_jpegs[tid]).decode()
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": "image/jpeg", "data": b64},
            })
        content.append({"type": "text", "text": (
            "Now rule. For EACH team give a 1-2 sentence verdict with deadpan comic "
            "authority — confident, absurd, quotable. Then pick exactly ONE winner.\n"
            "Reply with ONLY this JSON, no prose:\n"
            '{"verdicts": {' + ", ".join(f'"{t}": "..."' for t in team_ids) + '}, '
            '"winner": "' + team_ids[0] + '"}'
        )})

        msg = client.messages.create(
            model=DEFAULT_MODEL,
            max_tokens=600,
            messages=[{"role": "user", "content": content}],
        )
        raw = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        if raw.startswith("```"):
            raw = raw.strip("`")
            raw = raw[raw.find("{"):]
        data = json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        verdicts = {t: str(data.get("verdicts", {}).get(t, "")) or random.choice(_CANNED_VERDICTS)
                    for t in team_ids}
        winner = data.get("winner")
        if winner not in team_ids:
            winner = max(team_ids, key=lambda t: len(verdicts[t]))  # arbitrary but deterministic
        return {"verdicts": verdicts, "winner": winner, "source": "claude"}
    except Exception as e:
        print(f"[judge] Claude call failed ({type(e).__name__}: {e}) -> canned verdicts")
        return _canned(prompt, team_ids)
