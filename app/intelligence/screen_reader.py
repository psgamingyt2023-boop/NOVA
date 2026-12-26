"""Read what is on the screen, and say it in words.

Two ways, tried in this order:

 1. A key that can see images is connected (Gemini, Anthropic, OpenAI). The
    screenshot goes to it with the question, and the answer comes back as a
    sentence about what is actually on the screen.
 2. No such key. Then Windows' own OCR engine reads the text off the screen
    locally: no key, no network, no download. It is cruder, because OCR gives
    text without layout, so it is described as what it is.

What this module cannot do, and never claims: it cannot click, type or fix
anything. It reads. The boxes it can return are where a word sits, and pointing
at one is done by the layer that acts, not here. The screenshot lives in memory
for the length of one call and is never written to disk.
"""
from __future__ import annotations

import asyncio
import io
from typing import Callable, Dict, Optional

from app.intelligence import vision

MAX_WIDTH = 1600          # a wider screen is scaled down; text stays readable
MAX_OCR_CHARS = 6000
SCREEN_QUESTION = "What is on this screen? Answer in two or three short sentences."


class ScreenReadError(RuntimeError):
    """The screen could not be read, with the reason in plain words."""


def capture_png(max_width: int = MAX_WIDTH) -> bytes:
    """One frame of the screen as PNG bytes, or b"" when it cannot be read."""
    return _grab(max_width)


def _grab(max_width: int) -> bytes:
    try:
        from PIL import ImageGrab
    except Exception:                                          # noqa: BLE001
        return b""
    try:
        image = ImageGrab.grab()
        if image.mode != "RGB":
            image = image.convert("RGB")
        if max_width and image.width > max_width:
            height = max(1, round(image.height * (max_width / image.width)))
            image = image.resize((max_width, height))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue()
    except Exception:                                          # noqa: BLE001
        return b""


def native_png() -> bytes:
    """The primary screen at native resolution, or empty bytes when it cannot be read.

    Unscaled on purpose: the OCR boxes below are used to move the real pointer, and
    a box measured on a shrunk image would put the click somewhere else.
    """
    return _grab(0)


def ocr_boxes(png_bytes: bytes) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Each word Windows' OCR can find, with its box in screen pixels.

    Word-level rather than line-level, because a line can be a whole sentence and
    the target is usually one word inside it. Empty when the engine is missing.
    """
    if not png_bytes:
        return []
    try:
        from winsdk.windows.graphics.imaging import BitmapDecoder
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.storage.streams import DataWriter
    except Exception:                                          # noqa: BLE001
        return []
    try:
        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            return []
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(
                _ocr_boxes_async(png_bytes, engine, DataWriter, BitmapDecoder))
        finally:
            loop.close()
    except Exception:                                          # noqa: BLE001
        return []


async def _ocr_boxes_async(png_bytes: bytes, engine, writer_cls,
                           decoder_cls) -> list[tuple[str, tuple[int, int, int, int]]]:
    writer = writer_cls()
    writer.write_bytes(png_bytes)
    stream = writer.detach_stream()
    decoder = await decoder_cls.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    result = await engine.recognize_async(bitmap)
    boxes: list[tuple[str, tuple[int, int, int, int]]] = []
    for line in getattr(result, "lines", None) or []:
        for word in getattr(line, "words", None) or []:
            text = str(getattr(word, "text", "") or "").strip()
            if not text:
                continue
            try:
                box = word.bounding_rect
                boxes.append((text, (int(box.x), int(box.y),
                                     int(box.width), int(box.height))))
            except Exception:                                # noqa: BLE001
                continue
    return boxes


def local_ocr(png_bytes: bytes) -> str:
    """Text read by Windows' own OCR engine, or "" when it is not available.

    Windows 10 and 11 ship this engine with the language packs already
    installed, so it costs nothing to try. It is optional on purpose: a machine
    without it (or a non-Windows build) gets an empty string, not a crash.
    """
    if not png_bytes:
        return ""
    try:
        from winsdk.windows.graphics.imaging import BitmapDecoder
        from winsdk.windows.media.ocr import OcrEngine
        from winsdk.windows.storage.streams import DataWriter
    except Exception:                                          # noqa: BLE001
        return ""
    try:
        engine = OcrEngine.try_create_from_user_profile_languages()
        if engine is None:
            return ""
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(
                _ocr_async(png_bytes, engine, DataWriter, BitmapDecoder))
        finally:
            loop.close()
    except Exception:                                          # noqa: BLE001
        return ""


async def _ocr_async(png_bytes: bytes, engine, writer_cls, decoder_cls) -> str:
    """The part that has to be awaited: hand the bytes to Windows, read lines."""
    writer = writer_cls()
    writer.write_bytes(png_bytes)
    stream = writer.detach_stream()
    decoder = await decoder_cls.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    result = await engine.recognize_async(bitmap)
    lines = []
    for line in getattr(result, "lines", None) or []:
        text = " ".join(str(getattr(word, "text", "") or "")
                        for word in getattr(line, "words", None) or [])
        if text.strip():
            lines.append(text.strip())
    return "\n".join(lines)[:MAX_OCR_CHARS]


def read_screen(question: str = "",
                capture: Optional[Callable[[], bytes]] = None,
                ask: Optional[Callable[[bytes, str, str], Dict[str, str]]] = None,
                ocr: Optional[Callable[[bytes], str]] = None) -> Dict[str, str]:
    """Read the screen once. Returns {"answer", "source", "provider"}.

    Raises ScreenReadError when the screen cannot be read at all, so the caller
    can say the real reason instead of a generic failure.
    """
    capture = capture or capture_png
    ask = ask or vision.read_screenshot
    ocr = ocr or local_ocr

    image = capture()
    if not image:
        raise ScreenReadError(
            "I could not take a picture of the screen. On Windows this usually means "
            "the screen is locked or another app is capturing it."
        )
    asked = " ".join(str(question or "").split())[:300]

    if vision.vision_provider():
        try:
            result = ask(image, "image/png", asked or SCREEN_QUESTION)
        except Exception as error:                             # noqa: BLE001
            detail = str(error).strip() or error.__class__.__name__
            text = ocr(image)
            if text:
                return {"answer": text, "source": "local-ocr", "provider": "",
                        "note": "The screen reader failed (" + detail[:160]
                                + "), so the text was read by Windows OCR instead."}
            raise ScreenReadError(
                "The screen reader failed (" + detail[:200] + "), and Windows OCR "
                "found no text on the screen."
            ) from error
        answer = vision.one_line(result)
        return {"answer": answer, "source": "vision",
                "provider": str(result.get("provider", ""))}

    text = ocr(image)
    if text:
        return {"answer": text, "source": "local-ocr", "provider": "",
                "note": "Read offline by Windows OCR: the words on the screen, without layout."}
    raise ScreenReadError(
        "Screen reading needs one key that can see images. A free Gemini key is enough; "
        "add it in Settings and NOVA can read what is on the screen."
    )
