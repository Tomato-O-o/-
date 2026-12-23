"""Portable media fixtures. No shop, model, or personal media is read here."""
import io
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image
import engine


@lru_cache(maxsize=2)
def video(variant=0):
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "sample.mp4"
        engine.ff("-f", "lavfi", "-i", "testsrc2=size=360x480:rate=24:duration=3",
                  "-vf", f"hue=h={variant*90}", "-an", "-c:v", "libx264", out)
        return out.read_bytes()


def photo():
    data = io.BytesIO()
    Image.new("RGB", (480, 640), "#d88948").save(data, format="JPEG")
    return data.getvalue()


def scene_changes(out):
    colors = ["red", "green", "blue", "white", "black"]
    args = [part for color in colors
            for part in ("-f", "lavfi", "-i", f"color={color}:s=320x240:d=3:r=24")]
    engine.ff(*args, "-filter_complex", "concat=n=5:v=1:a=0", "-an", "-c:v", "libx264", out)
    return out
