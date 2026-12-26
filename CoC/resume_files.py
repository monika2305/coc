"""Turn an uploaded resume into the text a person would see.

Text a reader cannot see (white on white, tiny, off the page, marked hidden) is
returned separately so it can be reported and never credited. Hidden text is a
reason for a person to look, not proof of cheating: templates can contain it
without the applicant knowing.
"""
import io
import re
import zipfile
from typing import NamedTuple
from xml.etree import ElementTree

import numpy as np
import pymupdf

MIN_READABLE_PT = 3.0      # smaller than this cannot be read on a page
MIN_CONTRAST = 28          # out of 255, against what is really behind the text
SCAN_COVER = 0.7           # a scan is one picture covering most of the page
MAX_PAGES = 20
MAX_PIXELS = 2400           # longest side of a drawn page; a PDF can declare one metres wide
MAX_DOCX_XML = 20_000_000  # unpacked size; a small zip can expand enormously

# Characters that take up no space, including the "tag" block that can spell out
# whole sentences invisibly in plain text.
_INVISIBLE = re.compile("[\u200b\u2060\u2061-\u2064\ufeff\U000e0000-\U000e007f]")


class ResumeText(NamedTuple):
    text: str
    hidden: str


def read(content: bytes, filename: str) -> ResumeText:
    """Raises on a file that cannot be opened; callers decide what to tell people."""
    name = (filename or "").lower()
    if name.endswith(".pdf"):
        visible, hidden = _pdf(content)
    elif name.endswith(".docx"):
        visible, hidden = _docx(content)
    else:
        if b"\0" in content[:4096]:
            raise ValueError("this file type is not supported; use PDF or Word (.docx)")
        visible, hidden = content.decode("utf-8", errors="ignore"), ""
    return clean(visible, hidden)


def clean(visible: str, hidden: str = "") -> ResumeText:
    """Take invisible characters out of text, keeping any message they spell."""
    spelled = "".join(chr(ord(c) - 0xE0000) for c in visible if 0xE0020 <= ord(c) <= 0xE007E)
    return ResumeText(_INVISIBLE.sub("", visible), " ".join(f"{hidden} {spelled}".split()))


def warning(hidden: str) -> str:
    """What to tell people. It quotes nothing: hidden text may name the applicant."""
    count = len(hidden.split())
    if not count:
        return ""
    return (f"This resume contains {count} word{'s' if count != 1 else ''} that a reader cannot see. "
            "They were not counted. Templates can add hidden text without the applicant knowing.")


# --- PDF ---------------------------------------------------------------------

def _pdf(content):
    visible, hidden = [], []
    with pymupdf.open(stream=content, filetype="pdf") as doc:
        for number, page in enumerate(doc):
            if number >= MAX_PAGES:
                break
            data = page.get_text("dict", clip=pymupdf.INFINITE_RECT())
            scan = _is_scan(page)
            zoom = min(1.5, MAX_PIXELS / max(page.rect.width, page.rect.height, 1))
            picture = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            pixels = np.frombuffer(picture.samples, np.uint8).reshape(picture.height, picture.stride)
            pixels = pixels[:, :picture.width * 3].reshape(picture.height, picture.width, 3).astype(int)
            for block in data["blocks"]:
                for line in block.get("lines", []):
                    seen = []
                    for span in line["spans"]:
                        if span["text"].strip() and not _readable(span, page, pixels, scan):
                            hidden.append(span["text"])
                        else:
                            seen.append(span["text"])
                    if "".join(seen).strip():
                        visible.append("".join(seen))
    return "\n".join(visible) + "\n", " ".join(hidden)


def _is_scan(page):
    area = abs(page.rect) or 1
    return any(abs(pymupdf.Rect(i["bbox"]) & page.rect) / area > SCAN_COVER for i in page.get_image_info())


def _readable(span, page, pixels, scan):
    """Scanners put invisible, searchable text over the picture of each word, so on a
    scan it is enough that something is pictured there. Anything else must be legible."""
    box = pymupdf.Rect(span["bbox"]) * page.rotation_matrix
    on_page = box & page.rect
    if (span["size"] < MIN_READABLE_PT and not scan) or on_page.is_empty or abs(on_page) < abs(box) * 0.3:
        return False
    height, width = pixels.shape[:2]
    scale = width / page.rect.width
    x0, x1 = max(0, int(on_page.x0 * scale) - 1), min(width, int(on_page.x1 * scale) + 2)
    y0, y1 = max(0, int(on_page.y0 * scale) - 1), min(height, int(on_page.y1 * scale) + 2)
    region = pixels[y0:y1, x0:x1]
    edge = np.concatenate([region[0], region[-1], region[:, 0], region[:, -1]])
    colours, counts = np.unique(edge, axis=0, return_counts=True)
    behind = colours[counts.argmax()]
    if np.abs(region - behind).max() < MIN_CONTRAST:
        return False  # nothing there but background
    if scan:
        return True
    ink = np.array([(span["color"] >> shift) & 255 for shift in (16, 8, 0)])
    return np.abs(ink - behind).max() >= MIN_CONTRAST


# --- Word --------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx(content):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if archive.getinfo("word/document.xml").file_size > MAX_DOCX_XML:
            raise ValueError("the document is too large when unpacked")
        body = archive.read("word/document.xml")
    if b"<!DOCTYPE" in body[:2000] or b"<!ENTITY" in body:
        raise ValueError("the document contains unsupported XML")
    visible, hidden = [], []
    for paragraph in ElementTree.fromstring(body).iter(_W + "p"):
        seen = []
        for run in paragraph.iter(_W + "r"):
            text = "".join({_W + "t": n.text or "", _W + "tab": "\t", _W + "br": "\n"}.get(n.tag, "") for n in run)
            (hidden if text.strip() and _run_hidden(run, paragraph) else seen).append(text)
        visible.append("".join(seen))
    return "\n".join(visible) + "\n", " ".join(hidden)


def _run_hidden(run, paragraph):
    style = run.find(_W + "rPr")
    if style is None:
        return False

    def value(tag):
        node = style.find(_W + tag)
        return None if node is None else node.get(_W + "val", "true")

    if value("vanish") not in (None, "0", "false"):
        return True
    size = value("sz")  # half-points
    if size and size.isdigit() and int(size) / 2 < MIN_READABLE_PT:
        return True
    colour = value("color") or ""
    if not re.fullmatch("[0-9A-Fa-f]{6}", colour):
        return False
    if min(int(colour[i:i + 2], 16) for i in (0, 2, 4)) <= 255 - MIN_CONTRAST:
        return False
    # Nearly white. That is normal on a dark band, so only hidden with no fill behind it.
    fills = [n.get(_W + "fill", "auto") for scope in (style, paragraph) for n in scope.iter(_W + "shd")]
    return all(f.lower() in ("auto", "ffffff") for f in fills) and value("highlight") is None
