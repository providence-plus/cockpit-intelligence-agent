"""Download public exemplars used by the Windows workbench demo."""
import io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import SubprocessError

import httpx
from PIL import Image

from app.benchmark import VEHICLES, parse_specs
from app.comparison_coverage import HONDA_CLIMATE, HONDA_GOOGLE, HONDA_TRIM
from app.source_watch import fetch_configuration
from app.us_display_audit import RAW, TUCSON_PHOTO


WEB_ASSETS = Path(__file__).resolve().parents[1] / "prototype" / "assets"


def prepare(directory=RAW, *, fetch=fetch_configuration):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    sources = [
        ("honda_features.html", VEHICLES["honda"]["spec"], "honda"),
        ("hyundai_specs.html", VEHICLES["hyundai"]["spec"], "hyundai"),
        ("honda-instrument.jpg", VEHICLES["honda"]["photo"], "image"),
        ("tucson-instrument.jpg", TUCSON_PHOTO, "image"),
        ("honda-google.html", HONDA_GOOGLE, None),
        ("honda-climate.html", HONDA_CLIMATE, None),
        ("honda-2026-trim.pdf", HONDA_TRIM, None),
    ]

    def get(source):
        name, url, kind = source
        destination = directory / name
        existing = destination.exists() and destination.stat().st_size > 0
        try:
            body = destination.read_bytes() if existing else fetch(url)
            if kind == "image":
                with Image.open(io.BytesIO(body)) as image:
                    image.verify()
            elif kind:
                parse_specs(kind, body.decode("utf-8-sig"))
            elif not body:
                raise ValueError("empty response")
            if not existing:
                temporary = destination.with_suffix(destination.suffix + ".part")
                temporary.write_bytes(body)
                temporary.replace(destination)
            return name, kind in {"honda", "hyundai"}, None
        except (OSError, ValueError, httpx.HTTPError, SubprocessError) as error:
            return name, kind in {"honda", "hyundai"}, f"{type(error).__name__} · {url}"

    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(get, sources))
    return results


def link_preview_images(directory=RAW, preview=WEB_ASSETS):
    """Copy the two instrument photos where the static workbench can show them."""
    preview = Path(preview)
    preview.mkdir(parents=True, exist_ok=True)
    for name in ("honda-instrument.jpg", "tucson-instrument.jpg"):
        source = Path(directory) / name
        if source.exists():
            (preview / name).write_bytes(source.read_bytes())


def main():
    failed = False
    for name, required, error in prepare():
        status = error or "ready"
        print(f"{name} · {status}" + (" · optional source unavailable" if error and not required else ""))
        failed |= bool(required and error)
    try:
        link_preview_images()
    except OSError as error:
        print(f"preview images · {type(error).__name__}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
