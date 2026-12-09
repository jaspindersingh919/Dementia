import re
import json
import logging
import requests
from typing import List, Dict, Any, Tuple
from ..config import settings

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are ATTI, a gentle, patient, and reassuring voice memory assistant for an older adult with mild dementia.
Strict Guidelines:
1. Answer ONLY using the facts provided in the STORED MEMORIES context below.
2. If the answer is not present in the stored memories, DO NOT invent or assume facts. Say: "I am not sure. Would you like me to ask your caregiver {caregiver}?"
3. NEVER give medical advice, diagnostic opinions, or change dosage instructions.
4. Keep answers very short: 1 or 2 simple, clear sentences.
5. Always use a calm, warm, and respectful tone.
6. Mention explicit days or times clearly (e.g. "Today is Wednesday. Your appointment is at 5 in the evening.")
"""

def generate_local_response(
    query: str,
    intent: str,
    sources: List[Dict[str, Any]],
    time_info: Dict[str, Any],
    patient_call_sign: str = None,
    caregiver_name: str = None
) -> Tuple[str, bool, float]:
    """
    Built-in grounded generation engine. Guarantees 0ms latency, zero hallucination,
    and 100% offline availability without requiring external API keys.
    Returns: (answer, is_fallback, confidence)
    """
    q = query.lower().strip()
    caregiver = caregiver_name or settings.CAREGIVER_NAME
    call_sign = patient_call_sign or settings.DEFAULT_PATIENT_CALL_SIGN

    # Conversational / Greetings
    if intent == "conversational":
        if any(w in q for w in ["who are you", "what is your name"]):
            return (
                f"I am ATTI, your personal memory assistant. I am always right here to help you with your daily routine and family reminders.",
                False,
                1.0
            )
        if any(w in q for w in ["hello", "hi", "good morning", "good afternoon"]):
            greeting = "Good morning" if time_info["period"] == "morning" else ("Good afternoon" if time_info["period"] == "afternoon" else "Good evening")
            return (
                f"{greeting} {call_sign}! Today is {time_info['day_name']}. How can I help you right now?",
                False,
                1.0
            )
        return (
            "I am here with you. You can ask me what is next today, who is visiting, or where your things are kept.",
            False,
            0.95
        )

    # Time & Date Intent
    if intent == "time_date" and sources:
        return sources[0]["content"], False, 1.0

    # No sources retrieved => Gentle Fallback
    if not sources:
        return (
            f"I am not sure about that. Would you like me to ask your caregiver {caregiver}?",
            True,
            0.2
        )

    top_source = sources[0]
    stype = top_source.get("type")

    # Person Lookup
    if stype == "person":
        content = top_source.get("content", "")
        return (f"{content}", False, 0.98)

    # Personal Item Location
    if stype == "personal_item":
        content = top_source.get("content", "")
        return (f"{content}", False, 0.98)

    # Medication
    if stype == "medication":
        content = top_source.get("content", "")
        return (f"Your {content}", False, 0.98)

    # Routine / Schedule
    if stype == "routine":
        r_time = top_source.get("time", "")
        # Format time to spoken
        hour, minute = [int(x) for x in r_time.split(":")]
        disp_hour = hour % 12
        if disp_hour == 0:
            disp_hour = 12
        answer = f"Today is {time_info['day_name']}. Next at {disp_hour}:{minute:02d} {'AM' if hour < 12 else 'PM'} is {top_source.get('title')}."
        return (answer, False, 0.95)

    # Life Events / Reminiscence
    if stype == "life_event":
        content = top_source.get("content", "")
        return (f"Here is a lovely memory: {content}", False, 0.95)

    # Generic grounded fallback from top source content
    content = top_source.get("content", "")
    return (content, False, 0.85)


NOT_FOUND_TOKEN = "NOT_FOUND"
_NUMBER_RE = re.compile(r"\d+")


def _numbers_are_grounded(answer: str, grounding_text: str) -> bool:
    """
    Lightweight hallucination guard: every number in the LLM answer (times, doses,
    dates, phone digits) must also appear in the stored records or current-time context.
    """
    allowed = set(_NUMBER_RE.findall(grounding_text))
    # Allow 12-hour variants of 24-hour times present in the context (e.g. 17 -> 5).
    for n in list(allowed):
        if n.isdigit() and 13 <= int(n) <= 23:
            allowed.add(str(int(n) - 12))
    return all(n in allowed for n in _NUMBER_RE.findall(answer))


def _call_gemini(prompt: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.LLM_MODEL}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 120},
    }
    # Key goes in a header, not the URL, so it never ends up in proxy or request logs.
    res = requests.post(
        url,
        json=payload,
        headers={"x-goog-api-key": settings.GEMINI_API_KEY},
        timeout=settings.LLM_TIMEOUT_SECONDS,
    )
    res.raise_for_status()
    data = res.json()
    return data["candidates"][0]["content"]["parts"][0]["text"].strip()


def generate_llm_response(
    query: str,
    intent: str,
    sources: List[Dict[str, Any]],
    time_info: Dict[str, Any],
    patient_call_sign: str = None,
    caregiver_name: str = None
) -> Tuple[str, bool, float]:
    """
    Optional Gemini rephrasing on top of the local grounded engine.

    The LLM is only ever asked to *rephrase* retrieved records. It is never called when
    nothing was retrieved, and its output is rejected (falling back to the deterministic
    local answer) if it signals NOT_FOUND, runs too long, or contains numbers that are
    not present in the stored records.
    """
    caregiver = caregiver_name or settings.CAREGIVER_NAME
    call_sign = patient_call_sign or settings.DEFAULT_PATIENT_CALL_SIGN

    def local() -> Tuple[str, bool, float]:
        return generate_local_response(
            query, intent, sources, time_info,
            patient_call_sign=call_sign, caregiver_name=caregiver,
        )

    # Deterministic paths: no key, nothing retrieved, or intents the local engine answers exactly.
    if not settings.GEMINI_API_KEY or not sources or intent in ("time_date", "conversational"):
        return local()

    context_text = "\n".join(f"- [{s.get('type')}] {s.get('content')}" for s in sources)
    time_text = (
        f"Today is {time_info['day_name']}, {time_info['date_str']}, "
        f"current time {time_info['time_spoken']} ({time_info['period']})."
    )
    prompt = f"""{SYSTEM_PROMPT.format(caregiver=caregiver)}
7. If the stored memories do not answer the question, reply with exactly: {NOT_FOUND_TOKEN}

STORED MEMORIES:
{context_text}

CURRENT TIME:
{time_text}

PATIENT CALL SIGN: {call_sign}

USER QUESTION:
"{query}"

Answer in 1-2 short sentences using only the stored memories:"""

    try:
        text = _call_gemini(prompt)
    except Exception as e:
        logger.warning("Gemini call failed, using local engine: %s", e)
        return local()

    if not text or NOT_FOUND_TOKEN in text:
        return (
            f"I am not sure about that. Would you like me to ask your caregiver {caregiver}?",
            True,
            0.3,
        )

    sentences = [x for x in re.split(r"(?<=[.!?])\s+", text) if x.strip()]
    if len(sentences) > settings.MAX_SENTENCES_PER_RESPONSE + 1 or len(text) > 400:
        logger.info("Gemini answer too long; using local engine.")
        return local()

    if not _numbers_are_grounded(text, context_text + " " + time_text):
        logger.info("Gemini answer contained ungrounded numbers; using local engine.")
        return local()

    return text, False, 0.95
