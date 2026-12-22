"""Full decode and technical screening. No file is promoted on a technical result alone."""

import math
import re
import subprocess
import time

import cv2
import imageio_ffmpeg

from . import base as b

VERSION = "decode-1"


def probe(path):
    cap = cv2.VideoCapture(str(path))
    try:
        fps, count, w, h = [cap.get(k) for k in (5, 7, 3, 4)]
        if not cap.isOpened() or not all(
            x > 0 and math.isfinite(x) for x in [fps, count, w, h]
        ):
            raise ValueError("视频流损坏")
        samples = []
        for frac in (0, 0.2, 0.4, 0.6, 0.8, 1):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int((count - 1) * frac))
            ok, frame = cap.read()
            if not ok:
                raise ValueError("关键位置解码失败")
            grey = cv2.resize(
                cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY),
                (9, 8),
                interpolation=cv2.INTER_AREA,
            )
            samples.append(
                int(
                    "".join(
                        "1" if x else "0" for x in (grey[:, 1:] > grey[:, :-1]).flat
                    ),
                    2,
                )
            )
    finally:
        cap.release()
    # Keep native timestamps. Avoid decoding anything referenced outside the MP4.
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-nostdin",
        "-hide_banner",
        "-nostats",
        "-xerror",
        "-threads",
        "2",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-i",
        str(path),
        "-vf",
        "scale=320:-2,blackdetect=d=0.16:pix_th=0.05,freezedetect=n=-55dB:d=1.2",
        "-af",
        "volumedetect",
        "-progress",
        "pipe:1",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, timeout=120, check=False)
    log = res.stderr.decode("utf8", "replace")
    if res.returncode or b"progress=end" not in res.stdout:
        raise ValueError("全片解码失败")
    frames = int(re.findall(rb"frame=\s*(\d+)", res.stdout)[-1])
    if abs(frames - count) > 1:
        raise ValueError("帧数不符")
    seconds = count / fps
    ratio = next((r for r in b.RATIOS if abs(w / h - eval_ratio(r)) < 0.004), "其他")
    issues = []
    if ratio == "其他":
        issues.append("画幅不在试点范围")
    if seconds < 5 - 1 / fps or seconds > 60 + 1 / fps:
        issues.append("时长超出范围")
    if "black_start:" in log:
        issues.append("疑似黑帧")
    if "freeze_start:" in log:
        issues.append("疑似冻结")
    has_audio = "Audio:" in log
    volume = re.search(r"max_volume: (-?[\d.]+) dB", log)
    if has_audio and (not volume or float(volume[1]) < -50):
        issues.append("疑似静音异常")
    return {
        "decoded": True,
        "seconds": round(seconds, 3),
        "width": int(w),
        "height": int(h),
        "ratio": ratio,
        "fps": round(fps, 4),
        "frames": frames,
        "samples": samples,
        "audio": has_audio,
        "peakDb": float(volume[1]) if volume else None,
        "issues": issues,
        "version": VERSION,
    }


def eval_ratio(value):
    w, h = value.split(":")
    return int(w) / int(h)


def inspect(path, key):
    cache = b.HOME / "解码" / f"{key}-{VERSION}.json"
    if cache.exists():
        data = b.read(cache)
        if data.get("sha256") == key:
            return data
    try:
        data = probe(path)
        if b.digest(path) != key:
            raise ValueError("检查期间文件变化")
    except (
        ValueError,
        OSError,
        subprocess.TimeoutExpired,
        cv2.error,
        IndexError,
    ) as exc:
        return {
            "decoded": False,
            "issues": [str(exc) if isinstance(exc, ValueError) else "文件复检异常"],
        }
    data["sha256"] = key
    cache.parent.mkdir(exist_ok=True, parents=True)
    b.save(cache, data)
    return data


if __name__ == "__main__":
    start = time.monotonic()
    for i, path in enumerate(b.movies(), 1):
        path = b.local(path, b.MOVIES)
        result = inspect(path, b.digest(path))
        print(i, round(time.monotonic() - start, 2), result["issues"], flush=True)
