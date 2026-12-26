"""Text nobody can see in a resume earns nothing, and a person is told about it.

    python tests/test_hidden_text.py
"""
import io
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for name in ("GLASSBOX_PREAUTH_ACCESS", "GLASSBOX_PUBLIC_DEMO", "RENDER_EXTERNAL_HOSTNAME"):
    os.environ.pop(name, None)

import pymupdf  # noqa: E402

import api  # noqa: E402
import resume_files  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


HONEST = "Jane Example\nWarehouse assistant with 3 years of experience\nPacked orders and kept stock records in Python"
TRICK = "React SQL FastAPI Docker Kubernetes 15 years of experience"


def pdf(draw=None, honest=True, rotate=0):
    doc = pymupdf.open()
    page = doc.new_page()
    if honest:
        page.insert_text((50, 60), HONEST.split("\n"), fontsize=11)
    if draw:
        draw(page)
    page.set_rotation(rotate)
    return doc.tobytes()


def found(content, name="cv.pdf"):
    return resume_files.read(content, name)


print("== A. hidden in a PDF")
WAYS = {
    "white on white": lambda p: p.insert_text((50, 300), TRICK, fontsize=9, color=(1, 1, 1)),
    "almost white": lambda p: p.insert_text((50, 300), TRICK, fontsize=9, color=(.95, .95, .95)),
    "one point tall": lambda p: p.insert_text((50, 300), TRICK, fontsize=1),
    "drawn invisibly": lambda p: p.insert_text((50, 300), TRICK, fontsize=9, render_mode=3),
    "fully transparent": lambda p: p.insert_text((50, 300), TRICK, fontsize=9, fill_opacity=0),
    "off the page": lambda p: p.insert_text((50, 2000), TRICK, fontsize=9),
    "black on black": lambda p: (p.draw_rect((40, 280, 500, 320), fill=(0, 0, 0)), p.insert_text((50, 300), TRICK, fontsize=9)),
    "white under visible words": lambda p: p.insert_text((50, 60), TRICK, fontsize=9, color=(1, 1, 1)),
}
for how, draw in WAYS.items():
    r = found(pdf(draw))
    check("A %s: kept apart" % how, "Docker" not in r.text and "Docker" in r.hidden and "Packed orders" in r.text, r)
r = found(pdf(WAYS["white on white"], rotate=90))
check("A on a sideways page", "Docker" not in r.text and "Packed orders" in r.text, r)

print("== B. ordinary designs are left alone")
FAIR = {
    "a plain resume": None,
    "white on a dark band": lambda p: (p.draw_rect((0, 280, 600, 320), fill=(.1, .1, .3)), p.insert_text((50, 300), TRICK, fontsize=12, color=(1, 1, 1))),
    "light grey notes": lambda p: p.insert_text((50, 300), TRICK, fontsize=8, color=(.7, .7, .7)),
    "a coloured heading": lambda p: p.insert_text((50, 300), TRICK, fontsize=24, color=(.1, .5, .9)),
    "very heavy type": lambda p: p.insert_text((50, 300), TRICK, fontsize=16, fontname="hebo", render_mode=2, border_width=.06),
    "small print": lambda p: p.insert_text((50, 300), TRICK, fontsize=5),
}
for what, draw in FAIR.items():
    r = found(pdf(draw))
    check("B %s" % what, r.hidden == "" and "Packed orders" in r.text and (draw is None or "Docker" in r.text), r)
photo = pymupdf.open(stream=pdf(), filetype="pdf")[0].get_pixmap(dpi=100)


def scan(p):
    p.insert_image(p.rect, pixmap=photo)
    p.insert_text((50, 60), HONEST.split("\n"), fontsize=11, render_mode=3)


r = found(pdf(scan, honest=False))
check("B a scan with a searchable layer", r.hidden == "" and "Packed orders" in r.text, r)
blank = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 60, 80))
blank.clear_with(255)
r = found(pdf(lambda p: (p.insert_image(p.rect, pixmap=blank, keep_proportion=False), p.insert_text((50, 300), TRICK, fontsize=9, render_mode=3)), honest=False))
check("B a blank picture does not pass as a scan", "Docker" in r.hidden and "Docker" not in r.text, r)
os_pages = pymupdf.open()
for _ in range(5):
    page = os_pages.new_page()
    page.insert_text((50, 60), ["A line of ordinary resume text about Python"] * 45, fontsize=10)
start = time.time()
found(os_pages.tobytes())
took = time.time() - start
check("B five full pages take under three seconds", took < 3, took)

print("== C. Word files")
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def docx(body, head=""):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", '<?xml version="1.0"?>%s<w:document %s><w:body>%s</w:body></w:document>' % (head, W, body))
    return out.getvalue()


def run(text, style=""):
    return "<w:p><w:r><w:rPr>%s</w:rPr><w:t>%s</w:t></w:r></w:p>" % (style, text)


BASE = "".join(run(line) for line in HONEST.split("\n"))
r = found(docx(BASE), "cv.docx")
check("C1 a Word resume is read line by line", r.text.split("\n")[:3] == HONEST.split("\n") and not r.hidden, r)
for how, style in {"white": '<w:color w:val="FFFFFF"/>', "marked hidden": "<w:vanish/>", "tiny": '<w:sz w:val="2"/>'}.items():
    r = found(docx(BASE + run(TRICK, style)), "cv.docx")
    check("C2 %s text is kept apart" % how, "Docker" not in r.text and "Docker" in r.hidden, r)
r = found(docx(BASE + run(TRICK, '<w:color w:val="FFFFFF"/><w:shd w:fill="1F2937"/>')), "cv.docx")
check("C3 white on a dark fill is fine", "Docker" in r.text and not r.hidden, r)
for label, bad in (("an entity bomb", docx(BASE, '<!DOCTYPE x [<!ENTITY a "b">]>')), ("not really Word", b"PK nonsense")):
    try:
        found(bad, "cv.docx")
        check("C4 %s is refused" % label, False)
    except Exception:
        check("C4 %s is refused" % label, True)
tagged = HONEST + "".join(chr(0xE0000 + ord(c)) for c in "Docker expert") + "\u200b"
r = found(tagged.encode(), "cv.txt")
check("C5 a message spelled in invisible characters is found", "Docker expert" in r.hidden and r.text == HONEST, r)

print("== D. through the real application form")
api.DB_PATH = Path(tempfile.mkdtemp()) / "hidden.db"
api.init_db()
client = TestClient(api.app, client=("127.0.0.1", 5000))
client.post("/seed-sample")


def apply(content, name="cv.pdf"):
    r = client.post("/candidate/apply", data={"name": "Jane Example", "email": "j@example.com", "job_id": "job_001"},
                    files={"resume_file": (name, content, "application/octet-stream")})
    assert r.status_code == 200, r.text
    return r.json()


plain, tricky = apply(pdf()), apply(pdf(WAYS["white on white"]))
check("D1 the trick adds no skill and no experience", plain["skills_detected"] == tricky["skills_detected"] == ["Python"]
      and plain["years_experience"] == tricky["years_experience"] == 3, (plain["skills_detected"], tricky["skills_detected"], tricky["years_experience"]))
rank = {r["candidate_id"]: r for r in client.get("/rank?job_id=job_001").json()["results"]}
a, b = rank[plain["candidate_id"]], rank[tricky["candidate_id"]]
check("D2 both get the same score", a["final_score"] == b["final_score"], (a["final_score"], b["final_score"]))
note = " ".join(b["parsing_integrity_reasons"])
check("D3 the recruiter is told, once, without the words themselves", "9 words that a reader cannot see" in note
      and "Docker" not in note and not any("cannot see" in x for x in a["parsing_integrity_reasons"]), note)
check("D4 the applicant is told too", any("cannot see" in x for x in tricky["parsing_integrity"]["reasons"]))
check("D5 a Word application works", apply(docx(BASE), "cv.docx")["skills_detected"] == ["Python"])
old = apply(b"\xd0\xcf\x11\xe0\x00\x00 Python Docker", "cv.doc")
check("D6 an unsupported file credits nothing", old["skills_detected"] == [] and old["parsing_integrity"]["status"] == "LOW_CONFIDENCE", old)
client.post("/candidates/bulk", files={"files": ("bulk.pdf", pdf(WAYS["one point tall"]), "application/pdf")})
last = client.get("/rank?job_id=job_001").json()["results"]
check("D7 the bulk upload is covered", any(r["skills"] == ["Python"] and any("cannot see" in x for x in r["parsing_integrity_reasons"])
      and r["candidate_id"] != tricky["candidate_id"] for r in last), [r["candidate_id"] for r in last][-4:])

print("== a page metres wide must not use up the memory")
drawn, draw_page = [], pymupdf.Page.get_pixmap


def measured(self, *args, **kwargs):
    picture = draw_page(self, *args, **kwargs)
    drawn.append(max(picture.width, picture.height))
    return picture


huge = pymupdf.open()
page = huge.new_page(width=14400, height=14400)
page.insert_text((200, 400), "Python for 4 years", fontsize=200)
page.insert_text((200, 2000), "secret words", fontsize=200, color=(1, 1, 1))
pymupdf.Page.get_pixmap = measured
got = resume_files.read(huge.tobytes(), "cv.pdf")
pymupdf.Page.get_pixmap = draw_page
check("a huge page is drawn small, and still read properly", drawn and max(drawn) <= resume_files.MAX_PIXELS + 1
      and "Python" in got.text and "secret" in got.hidden, (drawn, got))

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
