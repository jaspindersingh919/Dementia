"""
Turn stored records into retrieval sources.

Each source carries:
  - "content": the full grounded detail (used for LLM grounding and the caregiver view)
  - "answer":  a short, natural sentence or two to speak to the patient
plus a few structured fields the generator needs. Both the intent retriever and the
BM25 ranker build sources here, so wording stays consistent.
"""
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

# Demo markers in seed data are useful on screen but should never be read aloud.
_DEMO_MARKERS = re.compile(r"\s*(\[[^\]]*\]|\((?:fictional\s+)?demo(?:nstration)?\s+data[^)]*\))", re.I)
_TIME_12H = re.compile(r"^\s*0?(\d{1,2}):(\d{2})\s*([AaPp][Mm])\s*(?:\(([^)]*)\))?\s*$")
_VERB_START = re.compile(r"^(visits|calls|meets|comes|stays|lives|works|spends|phones)\b", re.I)


def clean(text: Optional[str]) -> str:
    """Remove demo markers, collapse whitespace and duplicate punctuation."""
    if not text:
        return ""
    text = _DEMO_MARKERS.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    text = re.sub(r"([.!?])\.+", r"\1", text)
    return text


def sentence(text: Optional[str]) -> str:
    """Clean text and make sure it ends with exactly one terminal punctuation mark."""
    text = clean(text).rstrip(" ,;:")
    if not text:
        return ""
    return text if text[-1] in ".!?" else text + "."


def first_sentence(text: Optional[str]) -> str:
    text = clean(text)
    parts = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)
    return sentence(parts[0]) if parts and parts[0] else ""


def soften(name: str) -> str:
    """'Reading Glasses' -> 'reading glasses'; keeps acronyms and mixed-case words (ID, iPhone)."""
    return " ".join(w.lower() if w[:1].isupper() and w[1:].islower() else w for w in name.split())


def is_plural(name: str) -> bool:
    last = name.split()[-1].lower() if name.split() else ""
    return last.endswith("s") and not last.endswith("ss")


def spoken_time_24h(hhmm: str) -> str:
    """'21:30' -> '9:30 PM'"""
    try:
        hour, minute = (int(x) for x in hhmm.split(":")[:2])
    except (ValueError, AttributeError):
        return hhmm
    return f"{hour % 12 or 12}:{minute:02d} {'AM' if hour < 12 else 'PM'}"


def spoken_schedule(raw: str) -> str:
    """'08:30 AM (After Breakfast)' -> '8:30 AM, after breakfast'; other text passes through."""
    m = _TIME_12H.match(raw or "")
    if not m:
        return clean(raw).lower() if raw and not any(c.isdigit() for c in raw) else clean(raw)
    hour, minute, ampm, note = m.groups()
    out = f"{int(hour)}:{minute} {ampm.upper()}"
    return f"{out}, {note.strip().lower()}" if note else out


def schedule_minutes(raw: str) -> Optional[int]:
    """Minutes after midnight for a '08:30 AM'-style schedule, else None."""
    m = _TIME_12H.match(raw or "")
    if not m:
        return None
    hour, minute, ampm, _ = m.groups()
    hour = int(hour) % 12 + (12 if ampm.lower() == "pm" else 0)
    return hour * 60 + int(minute)


def taken_on_local_day(stored: Optional[str], now: Optional[datetime]) -> bool:
    """
    Was a medicine taken on the patient's current day?

    `stored` is UTC: "YYYY-MM-DD HH:MM" (or a bare UTC date from older records).
    `now` is the patient's local time (timezone-aware when the client sent its offset).
    """
    if not stored or now is None:
        return False
    stored = str(stored).strip()
    try:
        taken_utc = datetime.strptime(stored[:16], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    except ValueError:
        taken_utc = None

    if now.tzinfo is not None:
        if taken_utc is not None:
            return taken_utc.astimezone(now.tzinfo).date() == now.date()
        return stored[:10] == now.astimezone(timezone.utc).strftime("%Y-%m-%d")

    # No client offset: compare by date against both server-local and UTC "today".
    return stored[:10] in {now.strftime("%Y-%m-%d"), datetime.utcnow().strftime("%Y-%m-%d")}


def join_names(names) -> str:
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# ---------------------------------------------------------------- builders

def person_source(p) -> Dict[str, Any]:
    name = clean(p.name)
    late = name.lower().startswith("late ")
    display = name[5:].strip() if late else name
    relationship = soften(clean(p.relationship))
    first_name = display.split()[1] if display.split()[0].lower().rstrip(".") in ("dr", "mr", "mrs", "ms") and len(display.split()) > 1 else display.split()[0]

    intro = f"{display} is your late {relationship}." if late else f"{display} is your {relationship}."
    visit = clean(p.visit_schedule)
    if visit and _VERB_START.match(visit):
        detail = sentence(f"{first_name} {visit[0].lower()}{visit[1:]}")
    elif visit and not late:
        detail = sentence(visit)
    else:
        detail = first_sentence(p.notes)

    notes = clean(p.notes)
    if late and notes.lower().startswith("your "):
        parts = re.split(r"(?<=[.!?])\s+", notes)
        intro = sentence(f"{display} was {parts[0][0].lower()}{parts[0][1:]}")
        detail = sentence(parts[1]) if len(parts) > 1 else ""

    content = " ".join(x for x in [f"{display} is your {'late ' if late else ''}{relationship}.", sentence(p.notes), sentence(visit)] if x)
    return {
        "type": "person",
        "title": f"{display} ({clean(p.relationship)})",
        "content": content,
        "answer": f"{intro} {detail}".strip(),
        "phone": p.phone,
        "photo_url": p.photo_url,
    }


def item_source(it) -> Dict[str, Any]:
    name = soften(clean(it.item_name))
    verb = "are" if is_plural(name) else "is"
    answer = sentence(f"Your {name} {verb} {clean(it.location)}")
    return {
        "type": "personal_item",
        "title": clean(it.item_name),
        "content": " ".join(x for x in [answer, sentence(it.notes)] if x),
        "answer": answer,
    }


def medication_source(m, now: Optional[datetime] = None) -> Dict[str, Any]:
    name = clean(m.name)
    label = f"{name} ({clean(m.dosage)})" if m.dosage else name
    when = spoken_schedule(m.schedule_time)
    instructions = first_sentence(m.instructions)
    taken_today = taken_on_local_day(m.last_taken_date, now)
    due = sentence(f"Your {label} is due at {when}")
    return {
        "type": "medication",
        "title": name,
        "name": name,
        "when": when,
        "minutes": schedule_minutes(m.schedule_time),
        "taken_today": taken_today,
        "content": " ".join(x for x in [due, instructions] if x),
        "answer": " ".join(x for x in [due, instructions] if x),
    }


def routine_source(r) -> Dict[str, Any]:
    title = clean(r.title)
    when = spoken_time_24h(r.time)
    return {
        "type": "routine",
        "title": title,
        "time": r.time,
        "when": when,
        "content": " ".join(x for x in [sentence(f"At {when}: {title}"), sentence(r.description)] if x),
    }


def event_source(ev) -> Dict[str, Any]:
    period = clean(ev.date_or_period)
    period = re.sub(r"\s*[–-]\s*", " to ", period) if re.search(r"\d\s*[–-]\s*\d", period) else period
    description = sentence(ev.description)
    lead = f"Here is a lovely memory from {period}:" if period else "Here is a lovely memory:"
    return {
        "type": "life_event",
        "title": clean(ev.title),
        "content": " ".join(x for x in [sentence(f"{clean(ev.title)} ({period})" if period else ev.title), description] if x),
        "answer": f"{lead} {description}",
    }


def fact_source(f) -> Dict[str, Any]:
    answer = sentence(f.answer_or_detail)
    return {
        "type": "memory_fact",
        "title": clean(f.question_or_topic),
        "content": f"{clean(f.question_or_topic)}: {answer}",
        "answer": answer,
    }


def place_source(pl) -> Dict[str, Any]:
    where = sentence(f"{clean(pl.name)} is at {clean(pl.address_or_location)}")
    return {
        "type": "familiar_place",
        "title": clean(pl.name),
        "content": " ".join(x for x in [where, sentence(pl.description)] if x),
        "answer": " ".join(x for x in [where, first_sentence(pl.description)] if x),
    }
