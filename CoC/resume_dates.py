"""Work experience from what a resume states.

Rules, each of which exists because getting it wrong changes someone's score:

* dates under an education heading, or on a degree line, are not employment;
* overlapping roles are merged, so two jobs held at once count once;
* "Jan 2020 - Mar 2022" and "01/2020 - 03/2022" are read to the month;
* a resume with no usable dates yields None. The caller records that as unknown;
  nothing here supplies a plausible-looking number instead.
"""
import re
from datetime import datetime
from typing import Optional

MAX_YEARS = 15.0

_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_POINT = r"(?:(?P<%s_name>" + _MONTH + r")\.?,?\s+|(?P<%s_num>0?[1-9]|1[0-2])/)?(?P<%s_year>(?:19|20)\d\d)"
_RANGE = re.compile(
    r"(?<![\d/])(?<!\d[-.])" + _POINT % (("a",) * 3) + r"\s*(?:-|\u2013|\u2014|to|until|till)\s*(?:"
    + _POINT % (("b",) * 3) + r"|(?P<now>present|current|now|ongoing|date|today))\b(?!-\d)")

_EDUCATION_HEAD = re.compile(r"^\W*(?:education|academic|qualifications?|schooling)\b")
_OTHER_HEAD = re.compile(
    r"^\W*(?:(?:professional|work|employment|relevant|industry)\s+)?"
    r"(?:experience|employment|work history|career|internships?)\b")
_NEUTRAL_HEAD = re.compile(r"^\W*(?:skills|projects?|certifications?|achievements|summary|interests|awards)\b")
_DEGREE = re.compile(
    r"\b(?:b\.?\s?tech|m\.?\s?tech|b\.?e\.?|b\.?sc|m\.?sc|b\.?a\.|mba|bca|mca|ph\.?d|bachelor\w*|master'?s|"
    r"diploma|degree|university|college|school|cgpa|gpa|hsc|sslc|undergraduate)\b")


def _point(match, side):
    name, num = match.group(side + "_name"), match.group(side + "_num")
    month = _MONTHS[name[:3]] if name else int(num) if num else None
    return int(match.group(side + "_year")), month


def _is_heading(line):
    return len(line.split()) <= 5 and not re.search(r"\d", line)


def years_from_dates(text: str, today: Optional[datetime] = None) -> Optional[float]:
    """Total years of dated employment, or None when no employment dates exist."""
    today = today or datetime.now()
    spans, section, previous = [], None, ""
    for raw in (text or "").lower().splitlines():
        line = raw.strip()
        if not line:
            continue
        if _is_heading(line):
            if _EDUCATION_HEAD.match(line):
                section = "education"
            elif _OTHER_HEAD.match(line):
                section = "work"
            elif _NEUTRAL_HEAD.match(line):
                section = None
        studying = section == "education" or (
            section is None and (_DEGREE.search(line) or _DEGREE.search(previous)))
        previous = line if not _RANGE.search(line) else ""
        if studying:
            continue
        for m in _RANGE.finditer(line):
            start_year, start_month = _point(m, "a")
            start = start_year * 12 + (start_month or 1) - 1
            if m.group("now"):
                end = today.year * 12 + (today.month if start_month else 0)
            else:
                end_year, end_month = _point(m, "b")
                # A named end month was worked, so it counts; a bare year does not.
                end = end_year * 12 + (end_month or 0)
            end = min(end, today.year * 12 + today.month)
            if end > start:
                spans.append((start, end))
    if not spans:
        return None

    months, reach = 0, 0
    for start, end in sorted(spans):
        months += max(0, end - max(start, reach))
        reach = max(reach, end)
    return min(MAX_YEARS, round(months / 12.0, 1))


_STATED = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:\+|plus)?\s*(?:years?|yrs?)(?:\s+of)?\s+"
    r"(?:[a-z][\w/-]*\s+){0,3}?(?:experience|exp|working)\b"
    r"|\b(?:experience|exp)[:\s]+(\d+(?:\.\d+)?)\s*(?:\+|plus)?\s*(?:years?|yrs?)")


def stated_years(text: str) -> Optional[float]:
    """A total the resume states outright, such as "6 years of professional experience"."""
    match = _STATED.search((text or "").lower())
    return float(match.group(1) or match.group(2)) if match else None
