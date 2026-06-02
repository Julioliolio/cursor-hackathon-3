"""SPLIT-SCREEN FALLBACK — one webcam becomes N teams. No phones, no tunnel, no wifi.

It opens the laptop webcam, splits each frame into N vertical strips, and pushes each
strip to the SAME /ws/cam?party=X WebSocket the phones use. The server can't tell the
difference — engine, scoring, timer, judge and display are all unchanged.

Use this if the phone path ever fails on stage. Two people fighting over one webcam is
arguably funnier anyway.

Run (server must already be running on :8000):
  python-cv/.venv/bin/python web-game/split_source.py --teams 2 --preview
  # --preview shows the split + team labels on the laptop; drop it for headless.
  # set --teams to match the team count selected on the display.
"""
import argparse
import asyncio

import cv2
import websockets


async def feed(party, latest, url, fps, stop):
    backoff = 1
    while not stop.is_set():
        try:
            async with websockets.connect(f"{url}/ws/cam?party={party}", max_size=None) as ws:
                backoff = 1
                while not stop.is_set():
                    jpeg = latest.get(party)
                    if jpeg is not None:
                        await ws.send(jpeg)
                        try:
                            await asyncio.wait_for(ws.recv(), timeout=0.4)
                        except asyncio.TimeoutError:
                            pass
                    await asyncio.sleep(1 / fps)
        except Exception:
            await asyncio.sleep(backoff)
            backoff = min(5, backoff * 2)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--teams", type=int, default=2)
    ap.add_argument("--url", default="ws://localhost:8000")
    ap.add_argument("--device", type=int, default=0)
    ap.add_argument("--fps", type=float, default=6)
    ap.add_argument("--preview", action="store_true")
    a = ap.parse_args()

    letters = "ABCDEFGH"[:max(2, a.teams)]
    cap = cv2.VideoCapture(a.device)
    if not cap.isOpened():
        raise SystemExit(f"cannot open webcam device {a.device}")

    latest = {t: None for t in letters}
    stop = asyncio.Event()
    tasks = [asyncio.create_task(feed(t, latest, a.url, a.fps, stop)) for t in letters]
    loop = asyncio.get_running_loop()
    print(f"split source: {len(letters)} teams {list(letters)} -> {a.url}  (Ctrl-C to stop)")

    try:
        while not stop.is_set():
            ok, frame = await loop.run_in_executor(None, cap.read)
            if not ok:
                break
            h, w = frame.shape[:2]
            sw = w // len(letters)
            for i, t in enumerate(letters):
                strip = frame[:, i * sw:(i + 1) * sw].copy()
                ok2, enc = cv2.imencode(".jpg", strip, [cv2.IMWRITE_JPEG_QUALITY, 55])
                if ok2:
                    latest[t] = enc.tobytes()
            if a.preview:
                disp = frame.copy()
                for i, t in enumerate(letters):
                    x = i * sw
                    if i > 0:
                        cv2.line(disp, (x, 0), (x, h), (255, 255, 255), 2)
                    cv2.putText(disp, f"TEAM {t}", (x + 12, 44),
                                cv2.FONT_HERSHEY_DUPLEX, 1.2, (0, 0, 0), 6)
                    cv2.putText(disp, f"TEAM {t}", (x + 12, 44),
                                cv2.FONT_HERSHEY_DUPLEX, 1.2, (255, 255, 255), 2)
                cv2.imshow("SHOW ME - split source (press q to quit)", disp)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
            else:
                await asyncio.sleep(0)
    finally:
        stop.set()
        cap.release()
        if a.preview:
            cv2.destroyAllWindows()
        await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
