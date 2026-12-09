"""
Lexical BM25 ranker over a patient's stored records.

Used when intent-specific retrieval finds nothing, or when the question does not
match a known intent. It is pure Python (no model downloads), deterministic, and
only ever returns records that already exist for this patient, so it keeps the
"answer only from stored records" guarantee.
"""
import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..models import (
    DailyRoutine,
    FamiliarPlace,
    LifeEvent,
    Medication,
    MemoryFact,
    Person,
    PersonalItem,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "am", "i", "me", "my", "mine",
    "you", "your", "we", "our", "he", "she", "it", "they", "them", "his", "her", "its",
    "what", "who", "whom", "where", "when", "why", "how", "which", "do", "does", "did",
    "to", "of", "in", "on", "at", "for", "with", "about", "from", "by", "and", "or",
    "can", "could", "should", "would", "will", "tell", "please", "this", "that", "there",
    "have", "has", "had", "kept", "put", "again", "today", "now", "any", "some",
}

K1 = 1.5
B = 0.75


def tokenize(text: str) -> List[str]:
    tokens = _TOKEN_RE.findall((text or "").lower())
    out = []
    for t in tokens:
        if t in STOPWORDS or len(t) < 2:
            continue
        # Very light stemming so "glasses"/"glass", "visits"/"visit" match.
        if len(t) > 4 and t.endswith("es"):
            t = t[:-2]
        elif len(t) > 3 and t.endswith("s"):
            t = t[:-1]
        out.append(t)
    return out


def _scoped(query, model, patient_id: Optional[int]):
    if patient_id is not None:
        return query.filter(model.patient_id == patient_id)
    return query


def build_documents(db: Session, patient_id: Optional[int]) -> List[Dict[str, Any]]:
    """Turn every stored record into a (searchable text, source dict) document."""
    docs: List[Dict[str, Any]] = []

    for p in _scoped(db.query(Person), Person, patient_id).all():
        content = f"{p.name} is your {p.relationship}. {p.notes or ''}".strip()
        if p.visit_schedule:
            content += f" Visit: {p.visit_schedule}."
        docs.append({
            "text": f"{p.name} {p.relationship} {p.notes or ''} {p.keywords or ''} {p.visit_schedule or ''}",
            "source": {"type": "person", "title": f"{p.name} ({p.relationship})", "content": content,
                       "phone": p.phone, "photo_url": p.photo_url},
        })

    for it in _scoped(db.query(PersonalItem), PersonalItem, patient_id).all():
        docs.append({
            "text": f"{it.item_name} {it.item_name} {it.location} {it.keywords or ''}",
            "source": {"type": "personal_item", "title": it.item_name,
                       "content": f"Your {it.item_name} is kept {it.location}."},
        })

    for m in _scoped(db.query(Medication), Medication, patient_id).all():
        docs.append({
            "text": f"{m.name} {m.name} {m.dosage or ''} {m.purpose or ''} {m.instructions or ''} medicine",
            "source": {"type": "medication", "title": m.name,
                       "content": f"{m.name} ({m.dosage or ''}): {m.instructions or ''}. Scheduled for {m.schedule_time}."},
        })

    routines = _scoped(db.query(DailyRoutine), DailyRoutine, patient_id).filter(DailyRoutine.is_active == True)  # noqa: E712
    for r in routines.all():
        docs.append({
            "text": f"{r.title} {r.title} {r.category or ''} {r.description or ''}",
            "source": {"type": "routine", "title": r.title, "time": r.time,
                       "content": f"At {r.time}: {r.title}. {r.description or ''}".strip()},
        })

    for ev in _scoped(db.query(LifeEvent), LifeEvent, patient_id).all():
        docs.append({
            "text": f"{ev.title} {ev.title} {ev.category or ''} {ev.description} {ev.keywords or ''} {ev.date_or_period or ''}",
            "source": {"type": "life_event", "title": ev.title,
                       "content": f"{ev.title} ({ev.date_or_period or ''}): {ev.description}"},
        })

    facts = _scoped(db.query(MemoryFact), MemoryFact, patient_id).filter(MemoryFact.is_verified == True)  # noqa: E712
    for f in facts.all():
        docs.append({
            "text": f"{f.question_or_topic} {f.question_or_topic} {f.answer_or_detail}",
            "source": {"type": "memory_fact", "title": f.question_or_topic,
                       "content": f"{f.question_or_topic}: {f.answer_or_detail}"},
        })

    for pl in _scoped(db.query(FamiliarPlace), FamiliarPlace, patient_id).all():
        docs.append({
            "text": f"{pl.name} {pl.name} {pl.category or ''} {pl.address_or_location} {pl.description or ''}",
            "source": {"type": "familiar_place", "title": pl.name,
                       "content": f"{pl.name} is located at {pl.address_or_location}. {pl.description or ''}".strip()},
        })

    return docs


def bm25_rank(query: str, docs: List[Dict[str, Any]], top_k: int = 3,
              min_score: float = 0.5) -> List[Dict[str, Any]]:
    """Rank documents against the query with BM25 and return their source dicts."""
    q_terms = tokenize(query)
    if not q_terms or not docs:
        return []

    doc_tokens = [tokenize(d["text"]) for d in docs]
    n = len(docs)
    avgdl = sum(len(t) for t in doc_tokens) / n or 1.0
    df: Counter = Counter()
    for toks in doc_tokens:
        df.update(set(toks))

    scored = []
    for doc, toks in zip(docs, doc_tokens):
        if not toks:
            continue
        tf = Counter(toks)
        score = 0.0
        for term in set(q_terms):
            if term not in tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            freq = tf[term]
            score += idf * (freq * (K1 + 1)) / (freq + K1 * (1 - B + B * len(toks) / avgdl))
        if score >= min_score:
            scored.append((score, doc["source"]))

    scored.sort(key=lambda x: x[0], reverse=True)
    results = []
    for score, src in scored[:top_k]:
        results.append({**src, "score": round(score, 3)})
    return results


def search_records(query: str, db: Session, patient_id: Optional[int], top_k: int = 3) -> List[Dict[str, Any]]:
    return bm25_rank(query, build_documents(db, patient_id), top_k=top_k)
