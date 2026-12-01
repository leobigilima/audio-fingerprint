"""
Re-record the README demo GIF and screenshots against a running instance.

Drives the real UI in Chrome: opens a corpus track in the clip editor, picks a
segment, degrades it, identifies it, and captures each step. Nothing is
mocked -- the result card in the GIF is whatever the API actually returned.

    pip install playwright pillow           # dev-only, not in requirements.txt
    uvicorn deploy.server:app --port 7860   # in another terminal
    python docs/media/record_demo.py data/audio_expanded/<a CC BY track>

Uses the installed Google Chrome (channel="chrome"), so no browser download.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent
W, H = 1100, 900


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("track", type=Path)
    ap.add_argument("--url", default="http://localhost:7860")
    ap.add_argument("--start", type=float, default=62.0, help="clip start, seconds")
    args = ap.parse_args()

    frames: list[tuple[Image.Image, int]] = []   # (frame, hold in ms)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        page.goto(args.url)
        page.wait_for_selector("#pick")

        def snap(hold_ms: int, name: str | None = None, full: bool = False) -> None:
            png = page.screenshot(full_page=full)
            if name:
                (OUT / name).write_bytes(png)
            if not full:
                frames.append((Image.open(io.BytesIO(png)).convert("RGB"), hold_ms))

        snap(1500)

        page.set_input_files("#file", str(args.track))
        page.wait_for_selector("#clip:not([hidden])")
        page.wait_for_timeout(600)
        page.eval_on_selector(
            "#clip-start",
            "(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }",
            args.start,
        )
        page.locator("#clip").scroll_into_view_if_needed()
        page.evaluate("window.scrollTo(0, document.querySelector('#clip').offsetTop - 120)")
        page.wait_for_timeout(300)
        snap(1800, "clip-editor.png")

        # A clip that is audibly worse than the source: hiss at 0 dB SNR (noise
        # as loud as the music) through a speaker that cuts off above 1.5 kHz.
        for deg, value in (("white", 0), ("muffle", 2400)):
            page.check(f'[data-deg="{deg}"]')
            page.eval_on_selector(
                f'[data-deg-value="{deg}"]',
                "(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }",
                value,
            )
            page.wait_for_timeout(200)
            snap(1200)

        page.click("#clip-identify")
        page.wait_for_selector("#result:not(.hidden)", timeout=30_000)
        page.wait_for_timeout(400)
        page.evaluate("document.querySelector('#result').scrollIntoView({block: 'center'})")
        page.wait_for_timeout(300)
        snap(4000, "result.png")

        page.click('[role="tab"]:has-text("How it works")')
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(500)
        snap(2500, "how-it-works.png")

        page.click('[role="tab"]:has-text("Supported songs")')
        page.wait_for_selector("#songs table", timeout=15_000)
        page.wait_for_timeout(400)
        snap(2500, "supported-songs.png")

        browser.close()

    # Three-quarter size keeps the GIF quick to load on a GitHub README.
    small = [f.resize((W * 3 // 4, H * 3 // 4), Image.LANCZOS) for f, _ in frames]
    small[0].save(
        OUT / "demo.gif", save_all=True, append_images=small[1:],
        duration=[ms for _, ms in frames], loop=0, optimize=True,
    )
    print(f"wrote {OUT / 'demo.gif'} ({(OUT / 'demo.gif').stat().st_size // 1024} KB, {len(frames)} frames)")


if __name__ == "__main__":
    main()
