"""Where each line of a candidate's evidence came from.

Stored beside the evidence as {line: source}, written when the line is written.
RESUME_TEXT is the source of the resume itself, for lines the matcher quotes
straight from it. Anything unrecorded stays unrecorded; nothing is guessed.
"""
import json

DEMO = "demo"            # written by hand for the sample data
TEXT_RULES = "rules"     # picked out of a resume by keyword rules, no language model
UPLOADED = "uploaded"    # supplied ready-made in an uploaded data file
RESUME = "resume"        # the applicant's own resume text
RESUME_TEXT = "*"


def gemini(model_name: str) -> str:
    return f"gemini:{model_name}"


def record(lines, source, resume_text=None) -> str:
    """The stored form for lines that all came from one place."""
    found = {line.strip(): source for line in lines if line and line.strip()}
    if resume_text:
        found[RESUME_TEXT] = resume_text
    return json.dumps(found, ensure_ascii=False)


def merge(stored, old_lines, new_lines, source, clean) -> str:
    """Keep the source of lines that were already there; new ones get `source`.

    `clean` is the same splitting the lines go through before they are stored.
    A line that was there without a recorded source is left without one.
    """
    before = load(stored)
    origin = {part.strip(): before.get(line.strip()) for line in old_lines for part in clean([line])}
    found = {line.strip(): origin.get(line.strip(), source) for line in new_lines}
    found[RESUME_TEXT] = before.get(RESUME_TEXT)
    return json.dumps({k: v for k, v in found.items() if v}, ensure_ascii=False)


def load(stored) -> dict:
    return json.loads(stored) if stored else {}
