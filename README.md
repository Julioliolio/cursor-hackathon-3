# SHOW ME — THE GAME SHOW 🎪

A live, crowd-played party game for a projector. A big screen barks escalating demands;
teams use their phones as cameras and race to satisfy them. Two acts, one cumulative scoreboard.

- **ACT 1 — THE HUNT** · fast `SHOW ME X` rounds judged by **LibreYOLO** object detection. First team to show the target wins the point (**+1**).
- **ACT 2 — THE RECREATION** · teams physically recreate a famous artwork; a deadpan **AI art critic** scores faithfulness 0–100. Higher score wins the round (**+5**, so Act 2 can flip the game).

Phones are just cameras (browser → WebSocket). One Python/FastAPI server runs everything; the projector page is a separate screen. Built on LibreYOLO (MIT).

> **Repo layout:** the full app is here and **runs as-is**. The remaining work is *connecting the external services* — see **[Backend Owner — Integrations](#-backend-owner--integrations)**. That's the part to own: API keys, the public tunnel/hosting, and (optional) Supabase persistence.

---

## 🚀 Quickstart (local, ~2 min)

```bash
git clone https://github.com/Julioliolio/cursor-hackathon-3.git
cd cursor-hackathon-3

python3 -m venv .venv && source .venv/bin/activate     # Python 3.10–3.12
pip install -r requirements.txt

# (optional) live AI verdicts in Act 1 & 2:
cp .env.example .env        # then paste ANTHROPIC_API_KEY=sk-ant-...

# run server + HTTPS tunnel for phones (needs cloudflared: `brew install cloudflared`)
PY=.venv/bin/python ./run.sh
```

Then:
1. Open **`http://localhost:8000/display`** on the laptop driving the projector.
2. (optional) set the **team count** in the top bar.
3. Each team **scans its QR** → taps **TAP TO JOIN** → allows the camera (iOS: Safari). QR shows "✅ phone joined".
4. Press **▶ START**.

**No phones / no internet?** Use the bulletproof split-screen fallback — see [below](#-split-screen-fallback).

---

## 🎬 The show flow

```
TITLE → ACT 1 intro → [hunt rounds] → INTERSTITIAL (scores, "Act 2 worth 5×")
      → ACT 2 intro → [recreate rounds: show art → POSE countdown → critic → reveal] → GRAND FINALE
```

Per Act-1 round: huge `SHOW ME X`, ~8–15 s timer, first team to satisfy wins +1 (chime + flash).
Per Act-2 round: the artwork big + a ~30 s posing countdown, both teams' live previews, then each team's frozen frame + a critic score/roast, higher wins +5.

**Operator controls** (display top bar): **▶ START · ⏭ skip** (force-resolve a stuck round) **· ↺ restart** (also re-reads `rounds.py` so you can tune live).

---

## 🎛 Tuning (live-editable)

| What | Where |
|---|---|
| Rounds, prompts, targets, times, **which artworks** | `rounds.py` (re-read every **restart**) |
| Posing time / round points | `pose_seconds` / `points` per round in `rounds.py` |
| Detection confidence | `CONF=0.45 ./run.sh` (default 0.35) |
| Team count | display top bar, or `GAME_TEAMS=4 ./run.sh` |
| Model | `MODEL_FILE=LibreYOLOXn.pt` (lighter) or `MODEL_PATH=/abs/path.pt` |
| Pacing | `INTRO_SECS`, `REVEAL_SECS`, etc. in `server.py` |

- Act-1 `detect`/`count` targets **must** be exact COCO-80 class names (see `rounds.py` → `COCO_CLASSES`). `rounds.validate()` warns on typos at START.
- Act-2 `artwork` must be a file in `art/`. Eight are included (The Scream, Creation of Adam, American Gothic, Son of Man, Napoleon, Starry Night, Rothko, Pietà). Drop in more and reference them.
- The **phone-image loophole** (holding up a picture of a banana/dog and the model detecting it) is the *joke* for the hard rounds — don't patch it.

---

## 🔌 Backend Owner — Integrations

Everything below is the "connect the wires" work. The app already calls into each of these; you supply the credentials / hosting.

### 1) API keys — the AI judge & critic
Act-1 `judge` rounds and **all** Act-2 critic scoring call the Anthropic API.
```bash
# .env (auto-loaded) — or export in the shell
ANTHROPIC_API_KEY=sk-ant-...
JUDGE_MODEL=claude-3-5-sonnet-latest   # optional override (needs vision)
```
No key → the game still runs with **canned verdicts + plausible scores** (the display says "critic offline"). So this is safe to demo without a key, but live verdicts are the wow factor.

### 2) Public access for phones — cloudflared (or your own host)
Phone cameras need a **secure context** (HTTPS or localhost). A plain `http://<LAN-IP>` is blocked by browsers, and venue Wi-Fi often isolates phone↔laptop. The tunnel solves both.

- **Dev / event (zero config):** `./run.sh` runs `cloudflared tunnel --url http://localhost:8000`, grabs the `https://….trycloudflare.com` URL, and bakes it into the QR codes via `PUBLIC_BASE_URL`. Quick tunnels need no Cloudflare account.
- **Stable URL:** use a Cloudflare **named tunnel** (`cloudflared tunnel create`, map a hostname) and run the server as a service. Then set `PUBLIC_BASE_URL=https://yourhost` so QRs point at it.
- **Or deploy** the server anywhere that supports **WebSockets** (Fly.io, Render, a VM behind nginx/Caddy with WS upgrade). Detection is CPU — give it ~1–2 vCPU / 2 GB. Then phones hit your public HTTPS host directly; you can skip cloudflared.

WebSocket endpoints that must pass through any proxy: `/ws/cam`, `/ws/display`.

### 3) Optional persistence — Supabase
Scores are in-memory by default. To save games / show a leaderboard, wire **`persistence.py`** (a documented no-op stub). The server already calls `save_result()` at the GRAND FINALE and exposes **`GET /leaderboard`** → `get_leaderboard()`.
```bash
pip install supabase
# .env
SUPABASE_URL=...
SUPABASE_KEY=...
```
```sql
-- one-time, in Supabase SQL editor:
create table games (
  id bigint generated always as identity primary key,
  created_at timestamptz default now(),
  winner text, scores jsonb, rounds_played int
);
```
Then implement the two TODOs in `persistence.py` (insert on `save_result`, select on `get_leaderboard`). `enabled()` flips on automatically when both env vars are set.

### Environment variables
| Var | Required? | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | for live verdicts | Judge (Act 1) + Art Critic (Act 2) |
| `JUDGE_MODEL` | optional | Anthropic model (default `claude-3-5-sonnet-latest`) |
| `PUBLIC_BASE_URL` | optional | Public https origin baked into QR join links (run.sh sets it) |
| `GAME_TEAMS` | optional | Default team count (2–8) |
| `CONF` | optional | Detection confidence threshold (default 0.35) |
| `MODEL_FILE` / `MODEL_PATH` | optional | Which weights to load |
| `SUPABASE_URL` / `SUPABASE_KEY` | optional | Enable persistence (`persistence.py`) |

---

## 🛰 HTTP / WebSocket API

| Endpoint | Purpose |
|---|---|
| `GET /display` | projector / operator page |
| `GET /cam?party=A` | phone camera page for a team |
| `GET /state` | full game-state JSON (the broadcast contract) |
| `GET /health` | status, model, loaded artworks |
| `GET /qr?data=URL` | PNG QR code |
| `GET /art/<file>` | original artwork image |
| `GET /frame/<team>` | team's latest live frame (jpeg) |
| `GET /snapshot/<team>` | team's frozen recreation frame (jpeg) |
| `GET /leaderboard` | persistence hook output |
| `WS /ws/cam?party=A` | phone → server JPEG frames; server → phone live feedback JSON |
| `WS /ws/display` | server → screen game-state JSON; screen → server control cmds (`start`/`skip`/`restart`/`set_teams`/`next`) |

The **display is a thin client** over the `/ws/display` JSON state — you can rebuild the entire UI (`static/display.html`) without touching game logic.

---

## 🧱 Architecture

```
phone /cam?party=A ─┐                                  ┌─ /display  (projector; thin client over JSON state)
phone /cam?party=B ─┤   WS /ws/cam  (JPEG frames) ──▶  │
split_source.py  ──┘   server.py                       │   WS /ws/display  (game-state JSON broadcast)
                       ├─ Act 1: LibreYOLO detection   └─ phones get live "SHOW ME X" feedback back
                       ├─ Act 2: critic.py (Anthropic vision)
                       ├─ judge.py (Act-1 finale)
                       └─ persistence.py (optional Supabase)
```

Every game system reads ONE interface — `game.get_party_frames() -> {team: jpeg}` (freshest per team, stale dropped) — so phones and the split-screen webcam are interchangeable. Acts run sequentially, so detection and the LLM critic never load at the same time.

Files: `server.py` (engine + routing) · `rounds.py` (the script) · `judge.py` (Act-1 critic) · `critic.py` (Act-2 art critic) · `persistence.py` (Supabase hook) · `split_source.py` (webcam fallback) · `static/{cam,display}.html` · `art/` · `weights/`.

---

## 🆘 Split-screen fallback

No phones, tunnel, or Wi-Fi. One webcam, split into N strips, each strip becomes a team — pushed to the *same* `/ws/cam` interface, so the server is unchanged.

```bash
./run.sh --local                                        # server only, no tunnel
python split_source.py --teams 2 --preview              # one webcam → teams A/B
```

---

## 🐞 Troubleshooting

- **Phone camera won't open** → open the **HTTPS** QR link, not `http://<IP>`. iOS → Safari.
- **No tunnel URL** → laptop needs outbound internet for cloudflared; or `--local` + split-screen; or paste any https URL into the box on the display.
- **Detections don't fire** → lower `CONF`, improve light. `person`/`bottle`/`cell phone` are most reliable.
- **Critic says "offline"** → set `ANTHROPIC_API_KEY` in `.env`.
- **First run is slow / wants internet** → if `weights/LibreYOLO9t.pt` is missing, LibreYOLO downloads it once by name.

---

## 📜 Credits
Detection: **LibreYOLO** (MIT). Verdicts: **Anthropic Claude**. Artworks are public-domain reproductions used for a non-commercial party game. Built at Cursor Hackathon Madrid #3.
