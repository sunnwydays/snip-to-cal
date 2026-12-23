"""Reading the screen: text with Windows' own OCR, which stays on this PC."""
import threading

from PIL import Image, ImageOps, ImageStat

OCR_SCALE = 2           # small text reads much better enlarged
OCR_PAD = 20            # text touching the edge of a snip is easy to miss

# ---------------------------------------------------------------- text (on this PC only)


def read_text(img):
    """The text in the image, line by line."""
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        raise RuntimeError("Windows has no OCR language installed")
    gray = ImageOps.grayscale(img)
    if ImageStat.Stat(gray).median[0] < 128:        # light text on dark reads better the other way round
        gray = ImageOps.invert(gray)
    gray = ImageOps.expand(gray, OCR_PAD, int(ImageStat.Stat(gray).median[0]))
    scale = min(OCR_SCALE, OcrEngine.max_image_dimension / max(gray.size))
    gray = gray.resize((int(gray.width * scale), int(gray.height * scale)), Image.LANCZOS)

    data = DataWriter()
    data.write_bytes(gray.convert("RGBA").tobytes("raw", "BGRA"))
    bitmap = SoftwareBitmap.create_copy_from_buffer(data.detach_buffer(), BitmapPixelFormat.BGRA8, *gray.size)
    # not .get(): a thread that uses COM isn't allowed to block that way
    reading, done = engine.recognize_async(bitmap), threading.Event()
    reading.completed = lambda *_: done.set()
    if not done.wait(20):
        raise RuntimeError("Reading the text took too long")
    found = reading.get_results()
    return _lines([(w.bounding_rect, w.text) for line in found.lines for w in line.words])


def _lines(words):
    """Text from [(box, word)]. The engine splits and reorders lines of code, so they are rebuilt from positions."""
    if not words:
        return ""
    rows = []       # [middle, height, words]
    for box, word in sorted(words, key=lambda w: w[0].y + w[0].height / 2):
        middle = box.y + box.height / 2
        if rows and middle - rows[-1][0] < rows[-1][1] * 0.7:
            rows[-1][2].append((box, word))
        else:
            rows.append([middle, box.height, [(box, word)]])
    char = sorted(box.width / len(word) for box, word in words)[len(words) // 2]
    left = min(box.x for box, _ in words)
    out = []
    for _, _, row in rows:
        row.sort(key=lambda w: w[0].x)
        indent = round((row[0][0].x - left) / char)
        line = " " * (indent if indent > 1 else 0) + row[0][1]
        for (before, _), (box, word) in zip(row, row[1:]):
            line += (" " if box.x - (before.x + before.width) > char * 0.3 else "") + word
        out.append(line)
    return "\n".join(out)
