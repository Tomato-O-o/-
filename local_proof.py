"""Reviewed local cuts live outside the upload, export and direct-use catalogues."""

import re
import tempfile
import time
from pathlib import Path

import engine
import guanghe_review as review
import library
import material_match
import score
from p1 import base as b
from p1 import service

HOME = b.HOME / "本机试剪"
RULE = "local-proof-1"


def live(item, keys, story=None):
    if not re.fullmatch(r"[1-9]\d{7,18}", item) or not 1 <= len(keys) <= 6:
        raise ValueError("商品或来源无效")
    with review.database() as db:
        shops = material_match.shops(db)
        if len(shops) != 1:
            raise ValueError("请先确认店铺")
        shop = service.scope(shops[0])
        product = b.products(db, shop).get(item)
        if not product or product.get("conflictingTitles"):
            raise ValueError("无法确认商品")
        decisions = [material_match.last_decision(db, shop, key) for key in keys]
    rows = [library.entry(key) for key in keys]
    links, held = material_match.edit_links(rows)
    if story:
        import pepper_story

        primary = story["primary"]
        if (
            primary not in keys
            or links.get(primary) != item
            or sorted({row[0] for row in story["shots"]}) != keys
            or story != pepper_story.plan(primary, story["inserts"])
        ):
            raise ValueError("主片、搭配片或取景范围已变化")
        pepper_story.validate_sources(rows, primary, links, held, product["name"])
    elif held or any(links.get(key) != item for key in keys):
        raise ValueError("原片不可用或同款证据已变化")
    sources = {key: library.source(key) for key in keys}
    if any(b.digest(path) != key for key, path in sources.items()):
        raise ValueError("原片已变化")
    facts = b.fingerprint(
        [
            RULE,
            shop,
            item,
            product["name"],
            product.get("imageUrl"),
            decisions,
            [material_match.facts(row) for row in rows],
        ]
    )
    return b.fingerprint([facts, story]) if story else facts, sources, product["name"]


def lookup(item):
    if not re.fullmatch(r"[1-9]\d{7,18}", item):
        return None
    path = HOME / (item + ".json")
    if not path.exists():
        return None
    data = b.read(b.local(path, HOME))
    story = data.get("story")
    if story:
        import pepper_story

        if data.get("note") != pepper_story.NOTE:
            raise ValueError("搭配说明已变化")
    if story and story["shots"] != data["shots"]:
        return None
    facts, _, name = live(item, data["keys"], story)
    if facts != data["facts"] or data["item"] != item:
        return None
    movie = b.local(HOME / (data["sha"] + ".mp4"), HOME)
    if b.digest(movie) != data["sha"]:
        return None
    return movie, {
        "name": name,
        "seconds": data["seconds"],
        "ratio": "3:4",
        "sha": data["sha"],
        "note": data["note"],
        "previewOnly": True,
        "supportCount": len(story["inserts"]) if story else 0,
    }


def prepare(item, shots, note, *, story=None):
    """Render a timecoded, visually checked storyboard. Never create an upload offer."""
    start = time.monotonic()
    keys = sorted({row[0] for row in shots})
    if story and story["shots"] != shots:
        raise ValueError("搭配分镜已变化")
    facts, sources, _ = live(item, keys, story)
    if not 3 <= len(shots) <= 16 or not note.strip():
        raise ValueError("缺少分镜或复核说明")
    seconds = round(sum(row[2] for row in shots), 3)
    if not 5 <= seconds <= 60 or seconds != int(seconds):
        raise ValueError("试剪时长无效")
    HOME.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=HOME) as folder:
        tmp = Path(folder)
        movie = render(sources, shots, tmp, seconds)
        sha = b.digest(movie)
        if live(item, keys, story)[0] != facts:
            raise ValueError("剪辑中来源发生变化")
        movie.replace(HOME / (sha + ".mp4"))
        data = {
            "item": item,
            "keys": keys,
            "facts": facts,
            "sha": sha,
            "shots": shots,
            "story": story,
            "note": note,
            "seconds": seconds,
            "created": b.now(),
            "elapsed": round(time.monotonic() - start, 2),
        }
        b.save(HOME / (item + ".json"), data)
        return data


def render(sources, shots, tmp, seconds, *, cancel=None):
    args, graph = [], []
    dimensions = {}
    for i, (key, offset, duration, top, bottom, text) in enumerate(shots):
        engine.check_cancel(cancel)
        if not (
            0 <= top < bottom <= 1
            and bottom - top >= 0.55
            and offset >= 0
            and 1 <= duration <= 6
            and len(text) <= 16
            and duration >= len(text) * 0.16
        ):
            raise ValueError("分镜时长、字幕或取景区域无效")
        if key not in dimensions:
            dimensions[key] = engine.video_info(sources[key], cancel=cancel)
        layout = engine.safe_picture(dimensions[key], (720,960), (0,top,1,bottom), 'contain')
        caption = tmp / f"{i}.png"
        engine.subtitle(
            caption, text, 720, 960, guanghe=True, accent=i == 0, lower=True
        )
        args.extend(
            [
                "-ss",
                str(offset),
                "-t",
                str(duration),
                "-threads",
                "2",
                "-i",
                engine.media_path(sources[key]),
                "-i",
                caption,
            ]
        )
        # Remove embedded lettering before making either layer. Preserve the whole
        # clean image at native width and fill the margins with a defocused copy.
        graph.extend(
            [
                (
                    f"[{2 * i}:v]fps=30,setsar=1,crop=iw:ih*{bottom - top:.5f}:0:ih*{top},"
                    "setpts=PTS-STARTPTS,"
                    + engine.soft_background((720,960), layout['foreground'], f'proof{i}')
                    + f"[base{i}]"
                ),
                f"[base{i}][{2 * i + 1}:v]overlay=0:0,setsar=1,format=yuv420p[v{i}]",
            ]
        )
    graph.append(
        "".join(f"[v{i}]" for i in range(len(shots)))
        + f"concat=n={len(shots)}:v=1:a=0,settb=1/30,setpts=N[out]"
    )
    engine.check_cancel(cancel)
    music = tmp / "score.wav"
    score.generate(music, int(seconds), "轻快上新", 120, 328)
    movie = tmp / "proof.mp4"
    engine.ff(
        *args,
        "-i",
        music,
        "-filter_complex",
        ";".join(graph),
        "-map",
        "[out]",
        "-map",
        f"{2 * len(shots)}:a",
        "-r",
        "30",
        "-fps_mode",
        "cfr",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "16",
        "-threads",
        "5",
        "-c:a",
        "aac",
        "-af",
        f"volume=0.5,afade=t=out:st={seconds - 0.5}:d=0.5",
        "-t",
        str(seconds),
        "-movflags",
        "+faststart",
        movie,
        cancel=cancel,
    )
    engine.check_cancel(cancel)
    cap = engine.cv2.VideoCapture(str(movie))
    try:
        if abs(
            cap.get(engine.cv2.CAP_PROP_FRAME_COUNT) - seconds * 30
        ) > 2 or engine.video_info(movie, cancel=cancel)[:2] != (720, 960):
            raise ValueError("输出时长或画幅与计划不符")
    finally:
        cap.release()
    return movie
