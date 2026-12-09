# ATTI — Dementia Memory Assistant 🧠🎙️

**▶ Live demo: [atti-dementia-assistant.onrender.com](https://atti-dementia-assistant.onrender.com)**
Click **Continue as Demo Patient**, then tap the microphone (Chrome/Edge) or type a question such as *"Who is Ananya?"* or *"Where are my glasses?"*.
Hosted on Render's free plan, so the first load can take 30–50 seconds while it wakes up.

![ATTI patient screen](docs/screenshot.jpg)

> **Original project:** Parul and Mahek Aghija, Department of Computer Science & Engineering,
> Delhi Technical Campus, Greater Noida (GGSIPU), guided by Mr. Upendra Pandey (2026–27).
> Shared with permission.
>
> **Maintained and extended by:** [Jaspinder Singh](https://github.com/jaspindersingh919): security
> hardening, BM25 retrieval, guarded LLM rephrasing and cross-platform speech (see [What's new in this fork](#whats-new-in-this-fork)).

---

## 1. Overview & Motivation

Dementia progressively impairs short-term memory, orientation, and recall of daily routines, while long-term memory and familiar life history are often better preserved. Conventional tools (calendars, to-do lists, reminder apps) require typing, navigating complex screens, and remembering menus—all of which pose high cognitive barriers for people with memory decline.

**ATTI (Dementia Memory Assistant)** reverses this burden: **the assistant adapts to the person**. 
- The user simply taps a single large glowing button (or speaks naturally) to ask questions like:
  - *"What am I supposed to do this afternoon?"*
  - *"Who is Rahul?"*
  - *"Where did I put my glasses?"*
  - *"Did I take my medicine?"*
- The assistant delivers a short, simple, reassuring response **both spoken aloud (TTS) and displayed in large, accessible print**.
- **Strict Grounded RAG & Safety**: Answers are strictly grounded in verified personal records. When information is missing, the assistant **never hallucinates**—it gently replies:  
  `"I am not sure — would you like me to ask your caregiver Rahul?"`

---

## What's new in this fork

- **Token forgery fixed:** JWTs were signed with an empty secret by default. The secret is now mandatory in production and auto-generated (and persisted) in development.
- **BM25 retrieval:** A dependency-free BM25 ranker searches all of a patient's records when the intent rules find nothing, replacing hard-coded, seed-specific keywords.
- **Guarded LLM rephrasing:** Gemini is skipped when nothing was retrieved, must answer `NOT_FOUND` when the records don't cover the question, and any answer containing numbers absent from the records is discarded.
- **Cross-platform speech:** Server TTS on macOS, Windows (SAPI) and Linux (espeak), with a clean fallback to browser speech.
- **Developer setup:** `.env.example`, a Windows launcher (`start.ps1`) and line-ending rules.

---

## 2. System Architecture

```mermaid
flowchart TD
    User["👵 Patient / Older Adult"] -->|"Speech Input (STT)"| Client["📱 Accessible Frontend (React + Vite)"]
    Client -->|"Query + Client Timestamp"| API["⚡ FastAPI Backend Engine"]
    
    subgraph Backend_Processing ["RAG & Grounding Pipeline"]
        API --> Intent["Query Understanding & Intent Classifier"]
        Intent --> DateResolver["Clock & Relative Date Resolver"]
        Intent --> Retriever["Structured & Semantic Retriever"]
        Retriever --> DB[("SQLite Personal Database")]
        DB --> Grounding["Grounded Context Packager"]
        Grounding --> Generator["Dementia Communication NLG / Gemini"]
        Generator --> Safety["Safety & Hallucination Filter"]
        Safety --> Logger["Interaction & Repetition Logger"]
    end
    
    Safety -->|"Short Reassuring Answer + Spoken Text"| Client
    Client -->|"Spoken Aloud (TTS) + Large Print"| User
    
    Caregiver["👨‍⚕️ Family / Caregiver"] <-->|"Manage Memories, Routines, Review Logs"| Dashboard["Caregiver Portal"]
    Dashboard <--> API
```

---

## 3. Key Implemented Modules

### 3.1 Patient Voice-First Interface
- **Accessible Design**: High visual contrast, large typography, calm color palette (sky blues and soft emeralds).
- **Single-Tap Voice**: Web Speech API speech recognition (STT) with pulsating visual feedback when listening.
- **Natural Spoken Delivery (TTS)**: Answers read aloud in a gentle, slightly paced tone (0.92x rate) for cognitive ease, with a 1-tap "Listen Again" replay button.
- **Orientation & Scheduled Routine Banner**: Live date, day of week, digital clock, and proactive "Next Up" activity card.
- **Tap-to-Ask Suggestions**: Pill buttons for common questions when finding words is difficult.

### 3.2 Grounded Retrieval-Augmented Generation (RAG)
- **Grounded answer engine**: Answers only from the patient's stored records. The default offline engine composes answers directly from retrieved records, so it cannot invent facts.
- **Two-stage retrieval**: A rule-based intent classifier (English + common Hindi words) routes questions to people, medications, items, routines or life events. If that finds nothing, a dependency-free **BM25 ranker** (`backend/app/rag/ranker.py`) searches across all of the patient's records.
- **Guarded LLM rephrasing (optional)**: With a `GEMINI_API_KEY`, Gemini rephrases the retrieved records. It is never called when nothing was retrieved, must reply `NOT_FOUND` if the records don't answer the question, and any answer containing numbers (times, doses) that are not in the records is discarded in favour of the offline answer.
- **Date Arithmetic Resolver**: Resolves relative time words (*"today"*, *"tomorrow"*, *"this afternoon"*, *"tonight"*) against the user's local clock.
- **Dementia Communication Guidelines**:
  1. Maximum 1–2 short sentences.
  2. One piece of information at a time.
  3. Calm, respectful tone without patronizing language.
  4. Explicit day and time (*"Today is Wednesday. Your appointment is at 5:00 PM."*).
  5. Gentle fallback when data is missing: *"I am not sure — would you like me to ask your caregiver?"*.

### 3.3 Caregiver Management Portal
- **Overview & Repetition Analytics**:
  - Tracks total interactions and grounded accuracy rate.
  - **Repetitive Question Detection**: Identifies how many times the patient asked the same question, offering crucial clinical insights into memory progression.
  - **Unanswered Questions Log**: Highlights queries that triggered fallbacks so caregivers can add missing facts with one click.
- **People & Family Directory**: Stored names, relationship, phone numbers, visit times, and personal notes.
- **Daily Routines & Schedules**: Morning, afternoon, and evening routines with time badges.
- **Medication Management**: Dosage, purpose, instructions, and *"Mark Taken Today"* status logging.
- **Everyday Items (Lost & Found)**: Locations for glasses, keys, cane, and phone.
- **Reminiscence Therapy & Life Stories**: Preserving precious memories (career, marriage, childhood trips) to stimulate identity and comfort.

---

## 4. Technologies Used

| Layer | Technology |
|---|---|
| **Frontend** | React 18, TypeScript, Tailwind CSS, Lucide Icons, Vite |
| **Speech STT / TTS** | Web Speech API (`SpeechRecognition` & `SpeechSynthesis`) |
| **Backend** | Python 3, FastAPI, Uvicorn, Pydantic v2 |
| **Database** | SQLite with SQLAlchemy ORM |
| **AI / NLP** | Rule-based intent classifier, BM25 record ranker, date resolver, grounded NLG, optional Gemini rephrasing with grounding checks |
| **Auth** | JWT access + rotating refresh tokens, bcrypt password hashing |
| **Scheduling** | APScheduler for routine triggers |

---

## 5. Getting Started

### Configuration
Copy `backend/.env.example` to `backend/.env`. Everything is optional for local development:
- `JWT_SECRET_KEY`: if unset, a random secret is generated on first run and saved to `backend/.jwt_secret` (git-ignored). **Required** when `ATTI_ENV=production`.
- `GEMINI_API_KEY` / `LLM_MODEL`: enable optional LLM rephrasing.

### Quick Start (One Command)
macOS / Linux:
```bash
./start.sh
```
Windows (PowerShell):
```powershell
.\start.ps1
```

This will launch:
- **FastAPI Backend**: `http://127.0.0.1:8000` (Swagger docs at `/docs`)
- **React Frontend**: `http://127.0.0.1:5173`

### Manual Execution

1. **Backend**:
   ```bash
   cd backend
   python -m venv venv
   source venv/bin/activate        # Windows: venv\Scripts\activate
   pip install -r requirements.txt
   python run.py
   ```

2. **Frontend**:
   ```bash
   cd frontend
   npm run dev
   ```

### Deploy (one service on Render)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/jaspindersingh919/Dementia)

The `Dockerfile` builds the React app and serves it from FastAPI, so the frontend and API share one URL (no CORS or cross-site cookie setup). `render.yaml` sets production mode, generates the JWT secret and enables secure cookies. Add `GEMINI_API_KEY` in the Render dashboard if you want LLM rephrasing.

On the free plan the service sleeps when idle (first load takes ~30–50 s) and the SQLite demo database is re-seeded on every restart.

Run the same image locally:
```bash
docker build -t atti .
docker run -p 8000:8000 -e JWT_SECRET_KEY=$(python -c "import secrets;print(secrets.token_urlsafe(48))") -e ATTI_ENV=production atti
```

---

## 6. API Endpoints

- `POST /api/assistant/query` — Processes speech/text question, runs RAG, returns grounded answer.
- `GET /api/assistant/prompt-suggestions` — Returns contextual quick-tap prompts.
- `GET /api/assistant/status` — Assistant online and engine status.
- `GET /api/routines/current-banner` — Current time and active/next scheduled routine.
- `GET /api/routines` / `POST /api/routines` — Daily schedule CRUD.
- `GET /api/routines/medications` — Medications and dosage schedules.
- `POST /api/routines/medications/{id}/log-taken` — Logs medication taken.
- `GET /api/memories/people` — Family, doctor, and friend profiles.
- `GET /api/memories/items` — Everyday item locations.
- `GET /api/memories/events` — Life events and reminiscence memories.
- `GET /api/logs/analytics` — Caregiver analytics (repetition frequency, fallback rate).
- `GET /api/assistant/tts?text=...` — Server-side speech (macOS `say`, Windows SAPI or Linux espeak). Returns 501 if no engine is installed; the frontend then uses the browser's Web Speech API.

## 7. Testing

The backend tests are integration tests that call a running server:
```bash
cd backend
python run.py            # in one terminal
python -m pytest tests   # in another
```

Design and audit notes are kept in [`docs/audits/`](docs/audits/).
