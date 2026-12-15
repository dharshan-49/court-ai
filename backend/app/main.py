from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import jwt
from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openai import APIConnectionError, AuthenticationError, OpenAI, RateLimitError
from pydantic import BaseModel, EmailStr, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from pwdlib import PasswordHash
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("nyayaai")
DISCLAIMER = "IL (Indian Law) AI provides legal information for educational and assistance purposes only. The recommended case type, applicable laws, legal sections, court recommendations, and complaint draft are generated based on the information provided by the user and should not be considered legal advice. Please consult a qualified Advocate before filing any legal case or taking legal action."


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://nyayaai:nyayaai@localhost:5432/nyayaai"
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = ""
    jwt_secret: str = "development-only-replace-this-secret-before-deployment"
    frontend_origins: str = "http://localhost:5500,http://127.0.0.1:5500"
    cookie_secure: bool = False
    upload_dir: str = "/tmp/nyayaai-uploads" if os.getenv("VERCEL") else "./uploads"
    max_upload_bytes: int = 15 * 1024 * 1024
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
if len(settings.jwt_secret) < 32 or settings.jwt_secret.startswith("development-only"):
    if os.getenv("ENVIRONMENT", "development").lower() == "production":
        raise RuntimeError("Set a unique JWT_SECRET of at least 32 characters in production.")

session_cookie_samesite = "none" if settings.cookie_secure else "lax"
engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    connect_args={"timeout": 30} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
password_hash = PasswordHash.recommended()


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    cases: Mapped[list[Case]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class Case(Base):
    __tablename__ = "cases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    case_number: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(180), default="New legal matter")
    category: Mapped[str] = mapped_column(String(100), default="Being assessed")
    status: Mapped[str] = mapped_column(String(30), default="Draft")
    analysis_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    owner: Mapped[User] = relationship(back_populates="cases")
    messages: Mapped[list[Message]] = relationship(back_populates="case", cascade="all, delete-orphan", order_by="Message.created_at")
    documents: Mapped[list[Document]] = relationship(back_populates="case", cascade="all, delete-orphan", order_by="Document.created_at")
    activities: Mapped[list[CaseActivity]] = relationship(back_populates="case", cascade="all, delete-orphan", order_by="CaseActivity.created_at")


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    case: Mapped[Case] = relationship(back_populates="messages")


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    case_id: Mapped[str] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    storage_name: Mapped[str] = mapped_column(String(80), unique=True)
    content_type: Mapped[str] = mapped_column(String(120))
    size: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    case: Mapped[Case] = relationship(back_populates="documents")


class CaseActivity(Base):
    __tablename__ = "case_activities"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[str | None] = mapped_column(ForeignKey("cases.id", ondelete="CASCADE"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(String(240))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    case: Mapped[Case | None] = relationship(back_populates="activities")


class RegisterBody(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class ForgotBody(BaseModel):
    email: EmailStr


class MessageBody(BaseModel):
    content: str = Field(min_length=1, max_length=8000)


class ComplaintBody(BaseModel):
    complaint_draft: str = Field(min_length=1, max_length=30000)


def get_db():
    with SessionLocal() as db:
        yield db


def user_view(user: User) -> dict[str, Any]:
    return {"id": user.id, "full_name": user.full_name, "email": user.email}


def analysis_view(case: Case) -> dict[str, Any] | None:
    if not case.analysis_json:
        return None
    try:
        return json.loads(case.analysis_json)
    except json.JSONDecodeError:
        logger.exception("Stored analysis JSON is invalid for case %s", case.id)
        return None


def case_view(case: Case, include_messages: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {
        "id": case.id, "case_number": case.case_number, "title": case.title,
        "category": case.category, "status": case.status, "analysis": analysis_view(case),
        "created_at": case.created_at.isoformat(), "updated_at": case.updated_at.isoformat(),
        "documents": [{"id": d.id, "filename": d.filename, "size": d.size,
                       "content_type": d.content_type, "created_at": d.created_at.isoformat()}
                      for d in case.documents],
        "timeline": [{"kind": activity.kind, "message": activity.message,
                      "created_at": activity.created_at.isoformat()} for activity in case.activities],
    }
    if include_messages:
        result["messages"] = [{"role": m.role, "content": m.content, "created_at": m.created_at.isoformat()}
                              for m in case.messages]
    return result


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get("nyayaai_session")
    if not token:
        raise HTTPException(status_code=401, detail="Please sign in to continue.")
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"], options={"require": ["sub", "exp"]})
        user = db.get(User, payload["sub"])
    except (jwt.PyJWTError, KeyError):
        raise HTTPException(status_code=401, detail="Your session has expired. Please sign in again.")
    if not user:
        raise HTTPException(status_code=401, detail="Your account could not be found.")
    return user


def set_session_cookie(response: Response, user: User) -> None:
    token = jwt.encode({"sub": user.id, "exp": datetime.now(timezone.utc) + timedelta(hours=12)}, settings.jwt_secret, algorithm="HS256")
    response.set_cookie("nyayaai_session", token, httponly=True, secure=settings.cookie_secure,
                        samesite=session_cookie_samesite, max_age=12 * 60 * 60, path="/")


def owned_case(case_id: str, user: User, db: Session) -> Case:
    case = db.scalar(select(Case).where(Case.id == case_id, Case.user_id == user.id))
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")
    return case


def add_activity(db: Session, user_id: str, case_id: str | None, kind: str, message: str) -> None:
    db.add(CaseActivity(user_id=user_id, case_id=case_id, kind=kind, message=message))


def get_ai_client() -> OpenAI:
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="AI consultation is not configured. Add OPENAI_API_KEY to the backend environment.")
    base_url = settings.openai_base_url.strip() or None
    if not base_url and settings.openai_api_key.startswith("sk-or-v1-"):
        base_url = "https://openrouter.ai/api/v1"
    return OpenAI(api_key=settings.openai_api_key, base_url=base_url)


def configured_model() -> str:
    is_openrouter = (
        settings.openai_base_url.strip().startswith("https://openrouter.ai/")
        or settings.openai_api_key.startswith("sk-or-v1-")
    )
    if is_openrouter and settings.openai_model == "gpt-4o-mini":
        return "openai/gpt-4o-mini"
    return settings.openai_model


SYSTEM_PROMPT = f"""You are IL (Indian Law) AI, a careful Indian legal information assistant. You must only discuss laws, procedures, authorities, and courts in India. Never cite or recommend another country's law. You are not a lawyer and must not present information as legal advice.
Have a natural, respectful conversation. The first assistant response in a new consultation must ask the user to describe the issue in detail. Thereafter ask one intelligent, non-duplicate question at a time, use previous answers, skip irrelevant details, and stop asking once enough facts are available. If essential details are missing, return a single clear follow-up question and no analysis yet.
When enough facts exist, return an analysis. Never leave recommended_cases empty: identify a proportionate, fact-supported route, or clearly say that no filing can yet be responsibly identified and name the appropriate Indian Advocate/authority to consult. Rank up to three options where justified. Cite an Act or section only when the facts support it; say when exact provisions need verification. Avoid asserting jurisdiction without location facts. For immediate danger, prioritize contacting local emergency services/police.
Return ONLY valid JSON with this shape:
{{"reply":"one concise conversational response","complete":false,"analysis":null}}
When complete is true, analysis must be an object with: category, case_summary, recommended_cases (array of objects rank/name/reason), recommended_case_to_file, recommendation_reason, applicable_laws (array of objects name/explanation), possible_sections (array of objects name/explanation), recommended_authority, required_documents (array of strings), missing_evidence (array of strings), complaint_draft, next_steps (array of strings), disclaimer.
Use this exact disclaimer at the end of every completed analysis: {json.dumps(DISCLAIMER)}"""


def ask_ai(history: list[dict[str, str]]) -> tuple[str, dict[str, Any] | None]:
    client = get_ai_client()
    try:
        result = client.chat.completions.create(
            model=configured_model(), messages=history, response_format={"type": "json_object"},
            temperature=0.25, max_tokens=3000,
        )
        content = result.choices[0].message.content or ""
        data = json.loads(content)
        reply = data.get("reply")
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError("AI response did not contain a reply.")
        if data.get("complete") is not True:
            return reply.strip(), None
        analysis = data.get("analysis")
        if not isinstance(analysis, dict):
            raise ValueError("Completed AI response is missing its analysis.")
        if not analysis.get("recommended_cases"):
            case_name = analysis.get("recommended_case_to_file")
            analysis["recommended_cases"] = [{
                "rank": "Best option",
                "name": case_name or "Consult a qualified Indian Advocate to identify the appropriate filing",
                "reason": analysis.get("recommendation_reason") or "This is the most responsible next step based on the available information.",
            }]
        analysis["disclaimer"] = DISCLAIMER
        return reply.strip(), analysis
    except HTTPException:
        raise
    except AuthenticationError:
        logger.exception("AI provider rejected the configured API key")
        raise HTTPException(status_code=502, detail="The AI provider rejected its configured API key. Check that the key is active and belongs to the configured provider.")
    except RateLimitError:
        logger.exception("AI provider request was rate limited")
        raise HTTPException(status_code=503, detail="The AI provider rate limit or account quota was reached. Check the provider account and try again.")
    except APIConnectionError:
        logger.exception("Could not connect to the configured AI provider")
        raise HTTPException(status_code=503, detail="Could not connect to the AI provider. Check the provider endpoint and try again.")
    except (ValueError, json.JSONDecodeError, KeyError) as exc:
        logger.exception("Invalid response from legal analysis model")
        raise HTTPException(status_code=502, detail="The AI returned an incomplete response. Please try again.")
    except Exception as exc:
        logger.exception("AI consultation request failed")
        raise HTTPException(status_code=502, detail="AI consultation is temporarily unavailable. Please try again.")


app = FastAPI(title="IL (Indian Law) AI — Indian Legal Assistant API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.frontend_origins.split(",") if origin.strip()],
    allow_credentials=True, allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Content-Type"],
)


@app.on_event("startup")
def startup() -> None:
    Base.metadata.create_all(bind=engine)
    Path(settings.upload_dir).resolve().mkdir(parents=True, exist_ok=True)


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"status": "ok"}


@app.post("/api/auth/register")
def register(body: RegisterBody, response: Response, db: Session = Depends(get_db)):
    email = str(body.email).lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="An account with that email already exists.")
    user = User(full_name=body.full_name.strip(), email=email, password_hash=password_hash.hash(body.password))
    db.add(user)
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Could not register user")
        raise HTTPException(status_code=500, detail="We could not create your account. Please try again.")
    db.refresh(user)
    set_session_cookie(response, user)
    return user_view(user)


@app.post("/api/auth/login")
def login(body: LoginBody, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == str(body.email).lower()))
    if not user or not password_hash.verify(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    set_session_cookie(response, user)
    return user_view(user)


@app.post("/api/auth/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie("nyayaai_session", httponly=True, secure=settings.cookie_secure,
                           samesite=session_cookie_samesite, path="/")


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return user_view(user)


@app.post("/api/auth/forgot-password")
def forgot_password(body: ForgotBody):
    logger.info("Password reset requested; email delivery is not configured.")
    raise HTTPException(status_code=503, detail="Password reset email delivery is not configured. Please contact the service administrator.")


@app.get("/api/cases")
def list_cases(user: User = Depends(current_user), db: Session = Depends(get_db)):
    cases = db.scalars(select(Case).where(Case.user_id == user.id).order_by(Case.updated_at.desc())).all()
    return [case_view(case) for case in cases]


@app.post("/api/cases")
def create_case(user: User = Depends(current_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    case = Case(user_id=user.id, case_number=f"NYA-{now:%Y%m%d}-{uuid.uuid4().hex[:6].upper()}",
                title="New legal matter", category="Being assessed", status="Draft")
    db.add(case)
    db.flush()
    add_activity(db, user.id, case.id, "case_created", "Case workspace created.")
    db.commit()
    db.refresh(case)
    return case_view(case)


@app.get("/api/cases/{case_id}")
def get_case(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return case_view(owned_case(case_id, user, db), include_messages=True)


@app.patch("/api/cases/{case_id}/complaint")
def update_complaint(case_id: str, body: ComplaintBody,
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = owned_case(case_id, user, db)
    analysis = analysis_view(case)
    if not analysis or not analysis.get("complaint_draft"):
        raise HTTPException(status_code=404, detail="This case does not have a complaint draft yet.")
    analysis["complaint_draft"] = body.complaint_draft.strip()
    analysis["disclaimer"] = DISCLAIMER
    case.analysis_json = json.dumps(analysis, ensure_ascii=False)
    case.updated_at = datetime.now(timezone.utc)
    add_activity(db, user.id, case.id, "complaint_updated", "Complaint draft edits saved.")
    db.commit()
    return {"analysis": analysis}


@app.post("/api/cases/{case_id}/messages")
def create_message(case_id: str, body: MessageBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = owned_case(case_id, user, db)
    db.add(Message(case_id=case.id, role="user", content=body.content.strip()))
    db.flush()
    messages = db.scalars(
        select(Message).where(Message.case_id == case.id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(30)
    ).all()
    history = [{"role": "system", "content": SYSTEM_PROMPT}]
    history.extend(
        {"role": message.role, "content": message.content}
        for message in reversed(messages)
        if message.role in ("user", "assistant")
    )
    db.commit()
    try:
        reply, analysis = ask_ai(history)
        db.add(Message(case_id=case.id, role="assistant", content=reply))
        if analysis:
            category = analysis.get("category")
            if isinstance(category, str) and category.strip():
                case.category = category[:100]
                case.title = category[:180]
            case.status = "Draft"
            case.analysis_json = json.dumps(analysis, ensure_ascii=False)
        case.updated_at = datetime.now(timezone.utc)
        add_activity(db, user.id, case.id, "ai_recommendation" if analysis else "case_update",
                     "AI preliminary report generated." if analysis else "Consultation updated.")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"reply": reply, "analysis": analysis}


ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".mp3", ".wav", ".mp4", ".mov"}
ALLOWED_TYPES = {"application/pdf", "image/png", "image/jpeg", "image/webp", "text/plain", "audio/mpeg", "audio/wav", "audio/x-wav", "video/mp4", "video/quicktime", "application/octet-stream"}


@app.post("/api/cases/{case_id}/documents")
async def upload_document(case_id: str, file: UploadFile = File(...),
                          user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = owned_case(case_id, user, db)
    original_name = Path(file.filename or "document").name
    if Path(original_name).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="This file type is not supported.")
    if file.content_type and file.content_type not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail="This content type is not supported.")
    contents = await file.read(settings.max_upload_bytes + 1)
    if not contents:
        raise HTTPException(status_code=400, detail="The selected file is empty.")
    if len(contents) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="File exceeds the 15 MB upload limit.")
    storage_name = f"{uuid.uuid4().hex}{Path(original_name).suffix.lower()}"
    destination = Path(settings.upload_dir).resolve() / storage_name
    try:
        destination.write_bytes(contents)
        document = Document(case_id=case.id, filename=original_name[:255], storage_name=storage_name,
                            content_type=file.content_type or "application/octet-stream", size=len(contents))
        db.add(document)
        case.updated_at = datetime.now(timezone.utc)
        add_activity(db, user.id, case.id, "document_upload", f"Document uploaded: {original_name[:180]}")
        db.commit()
        db.refresh(document)
        return {"id": document.id, "filename": document.filename, "size": document.size,
                "content_type": document.content_type, "created_at": document.created_at.isoformat()}
    except Exception:
        destination.unlink(missing_ok=True)
        db.rollback()
        logger.exception("Document upload failed")
        raise HTTPException(status_code=500, detail="The document could not be saved.")
    finally:
        await file.close()


@app.get("/api/notifications")
def list_notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    activities = db.scalars(
        select(CaseActivity).where(CaseActivity.user_id == user.id)
        .order_by(CaseActivity.created_at.desc()).limit(50)
    ).all()
    return [{"id": item.id, "kind": item.kind, "message": item.message,
             "case_id": item.case_id, "created_at": item.created_at.isoformat()}
            for item in activities]


@app.get("/api/cases/{case_id}/complaint.pdf")
def complaint_pdf(case_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    case = owned_case(case_id, user, db)
    analysis = analysis_view(case)
    if not analysis or not analysis.get("complaint_draft"):
        raise HTTPException(status_code=404, detail="This case does not have a complaint draft yet.")
    from io import BytesIO
    output = BytesIO()
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="NyayaTitle", parent=styles["Title"], textColor="#821d27", spaceAfter=12))
    styles.add(ParagraphStyle(name="NyayaBody", parent=styles["BodyText"], leading=15, spaceAfter=9))
    doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=20 * mm, leftMargin=20 * mm, topMargin=20 * mm, bottomMargin=20 * mm)
    safe_text = lambda value: re.sub(r"\s+", " ", str(value)).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    story = [Paragraph("IL (INDIAN LAW) AI · INDIAN LEGAL ASSISTANT", styles["Heading2"]),
             Paragraph("Complaint draft — for review", styles["NyayaTitle"]),
             Paragraph(f"Case reference: {safe_text(case.case_number)} · {safe_text(case.category)}", styles["NyayaBody"]),
             Spacer(1, 8)]
    for line in str(analysis["complaint_draft"]).splitlines():
        story.append(Paragraph(safe_text(line) or "&nbsp;", styles["NyayaBody"]))
    story.extend([Spacer(1, 12), Paragraph(safe_text(DISCLAIMER), styles["Italic"])])
    doc.build(story)
    output.seek(0)
    return StreamingResponse(output, media_type="application/pdf",
                             headers={"Content-Disposition": f'attachment; filename="il-ai-{case.case_number}.pdf"'})

app_file = Path(__file__).resolve()
frontend_directory = app_file.parents[2] / "frontend"
if not frontend_directory.is_dir():
    frontend_directory = app_file.parents[1] / "frontend"
app.frontend("/", directory=str(frontend_directory))
