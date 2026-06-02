"""SHOW ME — THE GAME SHOW. Live crowd party game server (two acts, one scoreboard).

ACT 1 — THE HUNT:        "SHOW ME X" object rounds, judged by LibreYOLO detection (+1).
ACT 2 — THE RECREATION:  teams pose as a famous artwork, judged by a deadpan AI critic (+5).

Reuses the verified LibreYOLO core. One FastAPI app serves:
  GET  /cam?party=A     phone camera page (one phone per team)
  GET  /display         the projector / operator screen
  GET  /qr?data=...     server-side QR PNG (offline-safe)
  GET  /art/<file>      original artworks (Act 2)
  GET  /frame/<team>    that team's latest live frame (jpeg)
  GET  /snapshot/<team> that team's frozen recreation frame (jpeg, set at lock-in)
  WS   /ws/cam?party=A  phone -> server JPEG frames; server -> phone live feedback
  WS   /ws/display      server -> screen game-state JSON; screen -> server control cmds

ARCHITECTURE RULE: all game logic reads ONE interface, get_party_frames() ->
{team_id: jpeg_bytes} (freshest per team, stale dropped). Phones fill it via WS; the
split-screen fallback fills the SAME dict. Engine/scoring/judge/critic/display are
source-agnostic. Act 1 uses the detection model; Act 2 uses NO local model (LLM only),
and the acts run sequentially, so there's never double inference load.

Run:
  GAME_TEAMS=2 python -m uvicorn --app-dir web-game server:app --port 8000
"""
import asyncio
import io
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from PIL import Image

import rounds as rounds_mod
from judge import judge_round
import critic as critic_mod

# ---------------------------------------------------------------- config
MODEL_FILE = os.environ.get("MODEL_FILE", "LibreYOLO9t.pt")
CONF_THRESHOLD = float(os.environ.get("CONF", "0.35"))
DEFAULT_TEAMS = int(os.environ.get("GAME_TEAMS", "2"))
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
TEAM_LETTERS = "ABCDEFGH"

INTRO_SECS = 2.6        # "GET READY: SHOW ME X" before the clock
REVEAL_SECS = 4.5       # winner / verdict on screen
TITLE_SECS = 3.2        # opening title card
ACT_INTRO_SECS = 3.0    # "ACT 1 — THE HUNT"
INTERSTITIAL_SECS = 5.0 # scoreboard between acts
TICK = 0.08

STATIC = Path(__file__).resolve().parent / "static"


def _find_model():
    here = Path(__file__).resolve().parent
    cands = []
    if os.environ.get("MODEL_PATH"):
        cands.append(Path(os.environ["MODEL_PATH"]))
    cands += [here / MODEL_FILE, here / "weights" / MODEL_FILE,
              here.parent / "python-cv" / "weights" / MODEL_FILE]
    for c in cands:
        if c.exists():
            return str(c)
    return MODEL_FILE  # not found locally -> LibreYOLO downloads it by name (needs internet once)


MODEL_REF = _find_model()


def _find_art():
    here = Path(__file__).resolve().parent
    for c in [here / "art", here.parent / "art"]:
        if c.exists():
            return c
    return here / "art"


ART_DIR = Path(os.environ["ART_DIR"]) if os.environ.get("ART_DIR") else _find_art()

ACT_LABELS = {1: "ACT 1 — THE HUNT", 2: "ACT 2 — THE RECREATION"}
ACT_BLURBS = {1: "first team to show it wins the point", 2: "recreate the masterpiece — worth 5×. anything can happen."}

model = None  # loaded in lifespan


def detect_jpeg(jpeg: bytes):
    img = Image.open(io.BytesIO(jpeg)).convert("RGB")
    res = model(img)
    b = res.boxes
    names = res.names
    out = []
    for (x1, y1, x2, y2), conf, cls in zip(b.xyxy.tolist(), b.conf.tolist(), b.cls.tolist()):
        if conf < CONF_THRESHOLD:
            continue
        out.append({"label": names[int(cls)], "conf": float(conf)})
    return out


# ---------------------------------------------------------------- game state
class Game:
    def __init__(self):
        self.set_teams(DEFAULT_TEAMS)
        self.phase = "lobby"   # lobby|title|act_intro|intro|round|posing|judging|reveal|interstitial|gameover
        self.round_index = -1
        self.phase_start = time.monotonic()
        self.round_winner = None
        self.reveal_text = ""
        self.verdicts = {}
        self.crit_scores = {}
        self.judge_source = ""
        self.snapshots = {}
        self._judge_task = None
        self._judge_kind = ""
        self.rounds = list(rounds_mod.ROUNDS)

    def set_teams(self, n):
        n = max(2, min(len(TEAM_LETTERS), int(n)))
        self.team_ids = list(TEAM_LETTERS[:n])
        self.scores = {t: 0 for t in self.team_ids}
        self.frame_jpeg = {t: None for t in self.team_ids}
        self.frame_seq = {t: 0 for t in self.team_ids}
        self.last_seen = {t: 0.0 for t in self.team_ids}
        self.dets = {t: [] for t in self.team_ids}
        self.connected = {t: False for t in self.team_ids}
        self.snapshots = {}
        self._last_detected_seq = {t: -1 for t in self.team_ids}

    def get_party_frames(self):
        return {t: self.frame_jpeg[t] for t in self.team_ids if self.frame_jpeg[t] is not None}

    @property
    def cur(self):
        if 0 <= self.round_index < len(self.rounds):
            return self.rounds[self.round_index]
        return None

    def cur_act(self):
        c = self.cur
        return c.get("act", 1) if c else None

    # ----- win checks (act 1)
    def target_count(self, tid):
        c = self.cur
        if not c or c.get("type") not in ("detect", "count"):
            return 0
        return sum(1 for d in self.dets[tid] if d["label"] == c["target"])

    def satisfies(self, tid):
        c = self.cur
        if not c:
            return False
        if c["type"] == "detect":
            return self.target_count(tid) >= 1
        if c["type"] == "count":
            return self.target_count(tid) >= int(c.get("n", 1))
        return False

    def top_conf(self, tid):
        c = self.cur
        if not c or c.get("type") not in ("detect", "count"):
            return 0.0
        confs = [d["conf"] for d in self.dets[tid] if d["label"] == c["target"]]
        return round(max(confs), 2) if confs else 0.0

    # ----- transitions
    def start(self):
        try:
            import importlib
            importlib.reload(rounds_mod)
            self.rounds = list(rounds_mod.ROUNDS)
        except Exception as e:
            print("[game] could not reload rounds.py:", e)
        bad = rounds_mod.validate(self.rounds)
        if bad:
            print("[game] WARNING bad rounds (will never fire):", bad)
        self.scores = {t: 0 for t in self.team_ids}
        self.round_index = -1
        self.snapshots = {}
        self._enter_title()

    def restart(self):
        self.phase = "lobby"
        self.round_index = -1
        self.round_winner = None
        self.reveal_text = ""
        self.verdicts = {}
        self.crit_scores = {}
        self.snapshots = {}

    def _t(self):
        self.phase_start = time.monotonic()

    def _enter_title(self):
        self.phase = "title"; self._t()
        self.round_winner = None; self.verdicts = {}; self.reveal_text = ""

    def _enter_act_intro(self):
        self.phase = "act_intro"; self._t()

    def _enter_interstitial(self):
        self.phase = "interstitial"; self._t()

    def _enter_intro(self):
        self.phase = "intro"; self._t()
        self.round_winner = None; self.verdicts = {}; self.crit_scores = {}; self.reveal_text = ""

    def _enter_round(self):
        self.phase = "round"; self._t(); self.round_winner = None

    def _enter_posing(self):
        self.phase = "posing"; self._t(); self.round_winner = None
        self.snapshots = {}

    def _enter_reveal(self, text):
        self.phase = "reveal"; self._t(); self.reveal_text = text

    def _enter_gameover(self):
        self.phase = "gameover"; self._t()
        try:
            import persistence
            top = max(self.scores.values()) if self.scores else 0
            leaders = [t for t, s in self.scores.items() if s == top]
            persistence.save_result({
                "scores": dict(self.scores),
                "winner": leaders[0] if len(leaders) == 1 else "TIE",
                "rounds_played": len(self.rounds),
            })
        except Exception as e:
            print("[persist] save_result error:", e)

    def _advance(self):
        nxt = self.round_index + 1
        if nxt >= len(self.rounds):
            self._enter_gameover()
            return
        prev_act = self.rounds[self.round_index].get("act", 1) if 0 <= self.round_index < len(self.rounds) else None
        self.round_index = nxt
        cur_act = self.rounds[nxt].get("act", 1)
        if prev_act is not None and cur_act != prev_act:
            self._enter_interstitial()   # -> act_intro -> intro
        else:
            self._enter_intro()

    def _start_judging(self):
        self.phase = "judging"; self._t(); self.verdicts = {}; self._judge_kind = "judge"
        frozen = self.get_party_frames()
        self.snapshots = dict(frozen)
        objs = {t: [d["label"] for d in self.dets[t]] for t in frozen}
        prompt = self.cur["prompt"]
        prev = f'last round was "{self.rounds[self.round_index - 1]["prompt"]}"' if self.round_index > 0 else ""
        self._judge_task = asyncio.create_task(asyncio.to_thread(judge_round, prompt, frozen, objs, prev))

    def _start_critique(self):
        self.phase = "judging"; self._t(); self.verdicts = {}; self._judge_kind = "critic"
        frozen = self.get_party_frames()
        self.snapshots = dict(frozen)
        art_path = str(ART_DIR / self.cur["artwork"])
        self._judge_task = asyncio.create_task(asyncio.to_thread(critic_mod.critique_round, art_path, frozen))

    def time_left(self):
        c = self.cur
        dur = {"round": (c.get("time", 0) if c else 0), "posing": (c.get("pose_seconds", 30) if c else 0),
               "intro": INTRO_SECS, "title": TITLE_SECS, "act_intro": ACT_INTRO_SECS,
               "interstitial": INTERSTITIAL_SECS}.get(self.phase)
        if dur is None:
            return 0.0
        return max(0.0, dur - (time.monotonic() - self.phase_start))


game = Game()
display_sockets: set[WebSocket] = set()


# ---------------------------------------------------------------- engine loop
async def engine_loop():
    while True:
        await asyncio.sleep(TICK)
        try:
            now = time.monotonic()

            # 1) detect freshest unseen frame per team — ONLY when it matters (act 1)
            need_detect = game.phase in ("round", "intro") and game.cur and game.cur.get("type") in ("detect", "count")
            for t in game.team_ids:
                if need_detect:
                    seq = game.frame_seq[t]
                    if seq != game._last_detected_seq[t] and game.frame_jpeg[t] is not None:
                        game._last_detected_seq[t] = seq
                        try:
                            game.dets[t] = await asyncio.to_thread(detect_jpeg, game.frame_jpeg[t])
                        except Exception as e:
                            print("[detect] error:", e)
                if game.connected[t] and now - game.last_seen[t] > 4.0:
                    game.connected[t] = False

            # 2) phase machine
            p = game.phase
            if p == "title":
                if game.time_left() <= 0:
                    game.round_index = 0
                    game._enter_act_intro()
            elif p == "act_intro":
                if game.time_left() <= 0:
                    game._enter_intro()
            elif p == "interstitial":
                if game.time_left() <= 0:
                    game._enter_act_intro()
            elif p == "intro":
                if game.time_left() <= 0:
                    t = game.cur["type"] if game.cur else "detect"
                    if t == "judge":
                        game._start_judging()
                    elif t == "recreate":
                        game._enter_posing()
                    else:
                        game._enter_round()
            elif p == "round":
                if game.round_winner is None:
                    for t in game.team_ids:
                        if game.satisfies(t):
                            pts = game.cur.get("points", 1)
                            game.round_winner = t
                            game.scores[t] += pts
                            game._enter_reveal(f"TEAM {t} GOT IT!  (+{pts})")
                            break
                if game.round_winner is None and game.time_left() <= 0:
                    game._enter_reveal("NOBODY. SHAMEFUL.")
            elif p == "posing":
                if game.time_left() <= 0:
                    game._start_critique()
            elif p == "judging":
                if game._judge_task and game._judge_task.done():
                    res = game._judge_task.result()
                    game._judge_task = None
                    game.verdicts = res.get("verdicts", {})
                    game.crit_scores = res.get("scores", {})
                    game.judge_source = res.get("source", "")
                    w = res.get("winner")
                    pts = game.cur.get("points", 1)
                    if w == "TIE":
                        if game._judge_kind == "critic" and res.get("scores"):
                            top = max(res["scores"].values())
                            for t in game.team_ids:
                                if res["scores"].get(t) == top:
                                    game.scores[t] += pts
                        game.round_winner = "TIE"
                        game._enter_reveal(f"IT'S A TIE!  BOTH +{pts}")
                    elif w in game.team_ids:
                        game.scores[w] += pts
                        game.round_winner = w
                        game._enter_reveal(f"TEAM {w} WINS  (+{pts})")
                    else:
                        game.round_winner = None
                        game._enter_reveal("THE JUDGE ABSTAINS")
            elif p == "reveal":
                if now - game.phase_start >= REVEAL_SECS:
                    game._advance()

            await _broadcast(build_state())
        except Exception as e:
            print("[engine] loop error:", e)


# ---------------------------------------------------------------- state + broadcast
def join_urls(base):
    base = (base or "").rstrip("/")
    return {t: (f"{base}/cam?party={t}" if base else f"/cam?party={t}") for t in game.team_ids}


def build_state():
    c = game.cur
    act = game.cur_act()
    live = {}
    for t in game.team_ids:
        live[t] = {
            "connected": game.connected[t],
            "count": game.target_count(t),
            "top_conf": game.top_conf(t),
            "has_target": game.satisfies(t) if game.phase == "round" else False,
            "crit_score": game.crit_scores.get(t),
            "has_snapshot": t in game.snapshots and game.snapshots.get(t) is not None,
        }
    art = None
    if c and c.get("type") == "recreate":
        art = {"url": f"/art/{c['artwork']}", "title": c.get("title", ""),
               "artist": c.get("artist", ""), "points": c.get("points", 5)}
    return {
        "phase": game.phase,
        "team_ids": game.team_ids,
        "scores": game.scores,
        "round_index": game.round_index,
        "round_total": len(game.rounds),
        "act": act,
        "act_label": ACT_LABELS.get(act, ""),
        "act_blurb": ACT_BLURBS.get(act, ""),
        "round": ({"type": c["type"], "prompt": c["prompt"], "target": c.get("target"),
                   "n": c.get("n"), "points": c.get("points", 1),
                   "time": c.get("time"), "pose_seconds": c.get("pose_seconds")} if c else None),
        "art": art,
        "time_left": round(game.time_left(), 1),
        "round_winner": game.round_winner,
        "reveal_text": game.reveal_text,
        "verdicts": game.verdicts,
        "judge_source": game.judge_source,
        "live": live,
        "base_url": PUBLIC_BASE_URL,
        "join": join_urls(PUBLIC_BASE_URL),
        "final_winner": _final_winner() if game.phase == "gameover" else None,
    }


def _final_winner():
    if not game.scores:
        return None
    top = max(game.scores.values())
    leaders = [t for t, s in game.scores.items() if s == top]
    return leaders[0] if len(leaders) == 1 else "TIE"


async def _broadcast(state):
    if not display_sockets:
        return
    msg = json.dumps(state)
    dead = []
    for ws in list(display_sockets):
        try:
            await ws.send_text(msg)
        except Exception:
            dead.append(ws)
    for ws in dead:
        display_sockets.discard(ws)


# ---------------------------------------------------------------- app
@asynccontextmanager
async def lifespan(app: FastAPI):
    global model
    from libreyolo import LibreYOLO
    print(f"[server] loading {MODEL_REF} ...")
    model = LibreYOLO(MODEL_REF)
    print("[server] model ready; teams:", game.team_ids, "| art:", ART_DIR)
    task = asyncio.create_task(engine_loop())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

NO_CACHE = {"Cache-Control": "no-store"}


@app.get("/")
def root():
    return RedirectResponse("/display")


@app.get("/display")
def display_page():
    return FileResponse(STATIC / "display.html")


@app.get("/cam")
def cam_page():
    return FileResponse(STATIC / "cam.html")


@app.get("/state")
def state():
    return JSONResponse(build_state())


@app.get("/health")
def health():
    return {"ok": True, "model": MODEL_FILE, "teams": game.team_ids, "phase": game.phase,
            "art_dir": str(ART_DIR), "artworks": sorted(p.name for p in ART_DIR.glob("*.jp*g")) if ART_DIR.exists() else []}


@app.get("/leaderboard")
def leaderboard():
    try:
        import persistence
        return {"enabled": persistence.enabled(), "games": persistence.get_leaderboard()}
    except Exception as e:
        return {"enabled": False, "games": [], "error": str(e)}


@app.get("/qr")
def qr(data: str):
    import qrcode
    img = qrcode.make(data, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png", headers=NO_CACHE)


@app.get("/art/{name}")
def art(name: str):
    p = ART_DIR / os.path.basename(name)
    if p.exists():
        return FileResponse(p)
    return Response(status_code=404)


@app.get("/frame/{team}")
def frame(team: str):
    j = game.frame_jpeg.get(team.upper())
    if j:
        return Response(content=j, media_type="image/jpeg", headers=NO_CACHE)
    return Response(status_code=404)


@app.get("/snapshot/{team}")
def snapshot(team: str):
    j = game.snapshots.get(team.upper())
    if j:
        return Response(content=j, media_type="image/jpeg", headers=NO_CACHE)
    return Response(status_code=404)


def cam_feedback(party):
    c = game.cur
    fb = {
        "you": party,
        "phase": game.phase,
        "score": game.scores.get(party, 0),
        "prompt": c["prompt"] if c else "",
        "type": c["type"] if c else "",
        "target": (c.get("target") if c else None),
        "time_left": round(game.time_left(), 1),
        "found": game.satisfies(party) if game.phase == "round" else False,
        "count": game.target_count(party),
        "is_winner": game.round_winner == party,
        "act_label": ACT_LABELS.get(game.cur_act(), ""),
    }
    if c and c.get("type") == "recreate":
        fb["artwork_url"] = f"/art/{c['artwork']}"
        fb["title"] = c.get("title", "")
        fb["posing"] = game.phase == "posing"
    return fb


@app.websocket("/ws/cam")
async def ws_cam(ws: WebSocket):
    await ws.accept()
    party = (ws.query_params.get("party") or "A").upper()
    if party in game.team_ids:
        game.connected[party] = True
    print(f"[cam] team {party} connected")
    try:
        while True:
            data = await ws.receive_bytes()
            if party in game.frame_jpeg:
                game.frame_jpeg[party] = data
                game.frame_seq[party] += 1
                game.last_seen[party] = time.monotonic()
                game.connected[party] = True
            try:
                await ws.send_text(json.dumps(cam_feedback(party)))
            except Exception:
                pass
    except WebSocketDisconnect:
        if party in game.connected:
            game.connected[party] = False
        print(f"[cam] team {party} disconnected")


@app.websocket("/ws/display")
async def ws_display(ws: WebSocket):
    await ws.accept()
    display_sockets.add(ws)
    try:
        await ws.send_text(json.dumps(build_state()))
    except Exception:
        pass
    try:
        while True:
            raw = await ws.receive_text()
            try:
                cmd = json.loads(raw)
            except Exception:
                continue
            c = cmd.get("cmd")
            if c == "set_teams" and game.phase == "lobby":
                game.set_teams(cmd.get("n", DEFAULT_TEAMS))
            elif c == "start":
                game.start()
            elif c == "restart":
                game.restart()
            elif c == "skip":
                if game.phase == "round":
                    game._enter_reveal("SKIPPED.")
                elif game.phase == "posing":
                    game._start_critique()
                elif game.phase == "reveal":
                    game._advance()
                else:
                    _skip_meta()
            elif c == "next":
                game._advance()
            try:
                await _broadcast(build_state())
            except Exception as e:
                print("[ws_display] broadcast error:", e)
    except WebSocketDisconnect:
        display_sockets.discard(ws)
    except Exception as e:
        print("[ws_display] handler error:", e)
        display_sockets.discard(ws)


def _skip_meta():
    # collapse the current meta/lead-in card immediately
    p = game.phase
    if p == "title":
        game.round_index = 0; game._enter_act_intro()
    elif p == "act_intro":
        game._enter_intro()
    elif p == "interstitial":
        game._enter_act_intro()
    elif p == "intro":
        t = game.cur["type"] if game.cur else "detect"
        game._start_judging() if t == "judge" else (game._enter_posing() if t == "recreate" else game._enter_round())
    elif p == "judging":
        pass  # let it finish
