import logging
import os
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from datetime import datetime
from ..database import get_db
from ..models import InteractionLog, Patient
from ..schemas import QueryRequest, QueryResponse
from ..rag.retriever import retrieve_context
from ..rag.generator import generate_llm_response
from ..config import settings
from ..auth import get_current_patient

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/assistant", tags=["Assistant"])

@router.post("/query", response_model=QueryResponse)
def query_assistant(
    req: QueryRequest,
    current_patient: Patient = Depends(get_current_patient),
    db: Session = Depends(get_db)
):
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    # 1. Retrieve grounded records & intent for current patient
    intent, sources, time_info = retrieve_context(
        query=req.query,
        db=db,
        client_time_str=req.client_time,
        patient_id=current_patient.id
    )

    # 2. Generate response (grounded with dementia communication principles and patient personalization)
    answer, is_fallback, confidence = generate_llm_response(
        query=req.query,
        intent=intent,
        sources=sources,
        time_info=time_info,
        patient_call_sign=current_patient.call_sign,
        caregiver_name=current_patient.caregiver_name
    )

    # 3. Log interaction to DB for caregiver review
    log_entry = InteractionLog(
        patient_id=current_patient.id,
        timestamp=datetime.utcnow(),
        client_time=time_info.get("date_str", "") + " " + time_info.get("time_spoken", ""),
        query_text=req.query.strip(),
        intent=intent,
        response_text=answer,
        was_fallback=is_fallback,
        retrieved_records_count=len(sources),
        audio_played=False
    )
    db.add(log_entry)
    db.commit()

    return QueryResponse(
        answer=answer,
        spoken_text=answer,
        intent=intent,
        is_fallback=is_fallback,
        confidence=confidence,
        grounded_context=sources[0].get("content") if sources else None,
        sources=sources
    )

import socket

def get_lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

@router.get("/prompt-suggestions")
def get_prompt_suggestions():
    return {
        "suggestions": [
            "What do I do today?",
            "Who is Ananya?",
            "Where are my glasses?",
            "Did I take my medicine?",
            "Who is visiting this week?",
            "What day is it today?",
            "Where are my house keys?",
            "Tell me about my teaching days"
        ]
    }

@router.get("/status")
def get_system_status():
    lan_ip = get_lan_ip()
    network_app_url = settings.PUBLIC_APP_URL or f"http://{lan_ip}:5173"
    return {
        "status": "online",
        "patient_name": settings.DEFAULT_PATIENT_NAME,
        "caregiver_name": settings.CAREGIVER_NAME,
        "llm_engine": f"{settings.LLM_MODEL} (grounded rephrasing)" if settings.GEMINI_API_KEY else "Local grounded engine (offline, answers only from stored records)",
        "offline_ready": True,
        "lan_ip": lan_ip,
        "network_app_url": network_app_url
    }

import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from fastapi.responses import Response

TTS_CACHE_DIR = Path(tempfile.gettempdir()) / "atti_tts_cache"


def _synthesize_wav(text: str, wav_path: Path) -> bool:
    """
    Render text to a WAV file using whichever offline TTS engine the host has:
    macOS `say`, Windows SAPI (via PowerShell), or Linux espeak-ng/espeak.
    Returns False if no engine is available; the frontend then falls back to the
    browser's Web Speech API.
    """
    try:
        if shutil.which("say") and shutil.which("afconvert"):
            aiff_path = wav_path.with_suffix(".aiff")
            try:
                # Calm, slightly slower speech tempo for dementia comprehension
                subprocess.run(["say", "-v", "Samantha", "-r", "175", "-o", str(aiff_path), text], check=True, timeout=10)
                subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", str(aiff_path), str(wav_path)], check=True, timeout=10)
            finally:
                aiff_path.unlink(missing_ok=True)
            return wav_path.exists()

        powershell = shutil.which("powershell") or shutil.which("pwsh")
        if powershell:
            # Text and path are passed through environment variables, never interpolated
            # into the script, so user input cannot inject PowerShell code.
            script = (
                "Add-Type -AssemblyName System.Speech; "
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                "$s.Rate = -1; "
                "$s.SetOutputToWaveFile($env:ATTI_TTS_OUT); "
                "$s.Speak($env:ATTI_TTS_TEXT); $s.Dispose()"
            )
            env = {**os.environ, "ATTI_TTS_TEXT": text, "ATTI_TTS_OUT": str(wav_path)}
            subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", script],
                           check=True, timeout=20, env=env, capture_output=True)
            return wav_path.exists()

        espeak = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak:
            subprocess.run([espeak, "-s", "150", "-w", str(wav_path), text], check=True, timeout=10)
            return wav_path.exists()
    except Exception as e:
        logger.warning("TTS generation error: %s", e)
        wav_path.unlink(missing_ok=True)
    return False


@router.get("/tts")
def text_to_speech(text: str):
    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")

    clean_text = text.strip()[:600]
    TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    hash_id = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
    wav_path = TTS_CACHE_DIR / f"{hash_id}.wav"

    if wav_path.exists() or _synthesize_wav(clean_text, wav_path):
        return Response(content=wav_path.read_bytes(), media_type="audio/wav")

    raise HTTPException(
        status_code=501,
        detail="No server-side speech engine is available on this host; use browser speech instead.",
    )
