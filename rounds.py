"""Round configuration for SHOW ME — THE GAME SHOW (two acts, one scoreboard).

ACT 1 — THE HUNT      fast object rounds. First team to show the target wins +1.
ACT 2 — THE RECREATION teams physically recreate a famous artwork; a deadpan AI critic
                       scores faithfulness 0-100; higher score wins the round, worth +5
                       so Act 2 can flip the result. (critic.py)

The server re-reads this file every RESTART, so you can tune live. Reorder, trim, swap.

RULES
- type "detect" : win the instant the target class appears.       (act 1)
- type "count"  : win when you have >= n of the target at once.    (act 1)
- type "judge"  : Claude rules an abstract demand theatrically.    (act 1 flourish)
- type "recreate": pose as the artwork; AI critic scores it.       (act 2)
- detect/count "target" MUST be an exact COCO class (see COCO_CLASSES).
- recreate "artwork" MUST be a filename in the art/ folder.
"""

ROUNDS = [
    # ───────────────────────── ACT 1 — THE HUNT (+1 each) ─────────────────────────
    {"type": "detect", "act": 1, "prompt": "SHOW ME A PERSON",         "target": "person",     "time": 8},
    {"type": "detect", "act": 1, "prompt": "SHOW ME A PHONE",          "target": "cell phone", "time": 8},
    {"type": "detect", "act": 1, "prompt": "SHOW ME A BOTTLE",         "target": "bottle",     "time": 8},
    {"type": "detect", "act": 1, "prompt": "SHOW ME A BANANA",         "target": "banana",     "time": 15},  # phone-image loophole = the joke
    {"type": "count",  "act": 1, "prompt": "SHOW ME 3 PEOPLE AT ONCE", "target": "person", "n": 3, "time": 12},
    {"type": "detect", "act": 1, "prompt": "SHOW ME A DOG",            "target": "dog",        "time": 15},  # almost certainly phone images
    {"type": "judge",  "act": 1, "prompt": "SHOW ME REGRET",           "time": 10},                          # Claude rules it

    # ──────────────────── ACT 2 — THE RECREATION (+5 each, comeback) ───────────────
    {"type": "recreate", "act": 2, "prompt": "RECREATE THIS", "artwork": "the_scream.jpg",
     "title": "The Scream", "artist": "Edvard Munch, 1893", "pose_seconds": 30, "points": 5},
    {"type": "recreate", "act": 2, "prompt": "RECREATE THIS", "artwork": "creation_of_adam.jpg",
     "title": "The Creation of Adam", "artist": "Michelangelo, 1512", "pose_seconds": 30, "points": 5},
    {"type": "recreate", "act": 2, "prompt": "RECREATE THIS", "artwork": "rothko_orange_red_yellow.jpg",
     "title": "Orange, Red, Yellow", "artist": "Mark Rothko, 1961", "pose_seconds": 30, "points": 5},  # absurd finale
]

# More artwork available in art/ — swap any into the recreate rounds above:
#   son_of_man.jpg            "The Son of Man" — Magritte, 1964            (1 figure, bowler hat)
#   napoleon_crossing_the_alps.jpg "Napoleon..." — David, 1801            (1 figure + a "horse")
#   american_gothic.jpg       "American Gothic" — Grant Wood, 1930         (2 figures, pitchfork)
#   starry_night.jpg          "The Starry Night" — Van Gogh, 1889          (0 figures, pure chaos)
#   pieta.jpg                 "Pieta" — Bouguereau, 1876                   (many figures, brutal)

# The 80 classes LibreYOLO (COCO) knows. detect/count targets must be one of these.
COCO_CLASSES = [
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
    "boat", "traffic light", "fire hydrant", "stop sign", "parking meter", "bench",
    "bird", "cat", "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra",
    "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat", "baseball glove",
    "skateboard", "surfboard", "tennis racket", "bottle", "wine glass", "cup",
    "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich", "orange",
    "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop", "mouse",
    "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair drier", "toothbrush",
]


def validate(rounds=ROUNDS):
    """Catch typo'd targets/artworks before they silently never fire on stage."""
    import pathlib
    art_dir = None
    for c in [pathlib.Path(__file__).resolve().parent / "art",
              pathlib.Path(__file__).resolve().parent.parent / "art"]:
        if c.exists():
            art_dir = c
            break
    bad = []
    for i, r in enumerate(rounds):
        if r["type"] in ("detect", "count") and r.get("target") not in COCO_CLASSES:
            bad.append((i, r.get("prompt"), "BAD TARGET", r.get("target")))
        if r["type"] == "recreate":
            if not r.get("artwork"):
                bad.append((i, r.get("prompt"), "NO ARTWORK", None))
            elif art_dir and not (art_dir / r["artwork"]).exists():
                bad.append((i, r.get("prompt"), "MISSING FILE", r.get("artwork")))
    return bad
