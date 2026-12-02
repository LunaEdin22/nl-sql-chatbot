from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.database import (
    engine,
    execute_sql_query,
    get_database_url,
    get_schema_summary,
    init_db,
    log_audit,
)
from app.nl_engine import translate_natural_language, validate_sql_safety

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db(engine)
    yield


app = FastAPI(
    title="NL2DB Chatbot API",
    description="Natural Language Chatbot for querying and manipulating relational databases safely.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=500, json_schema_extra={"example": "Total sales by category"})
    confirm_mutation: bool = Field(
        default=False,
        description="Must be true to execute UPDATE or DELETE statements.",
    )


class ChatResponse(BaseModel):
    status: str
    operation: str
    explanation: str
    generated_sql: str
    params: Dict[str, Any]
    engine_mode: str
    requires_confirmation: bool
    columns: List[str]
    rows: List[Dict[str, Any]]
    rows_affected: int
    elapsed_ms: float


@app.get("/", include_in_schema=False)
def serve_chat_ui():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health():
    db_url = get_database_url()
    db_backend = "sqlite" if db_url.startswith("sqlite") else "postgresql"
    return {"status": "ok", "database": db_backend, "service": "nl2db-chatbot"}


@app.get("/api/schema")
def get_schema():
    return {"tables": get_schema_summary(engine)}


@app.post("/api/reset")
def reset_demo_database():
    init_db(engine, force_reset=True)
    return {"status": "reset_complete", "tables": get_schema_summary(engine)}


@app.post("/api/chat", response_model=ChatResponse)
def chat_with_database(req: ChatRequest):
    schema = get_schema_summary(engine)
    try:
        plan = translate_natural_language(req.message, schema)
        validate_sql_safety(plan.sql)
    except ValueError as err:
        log_audit(req.message, "BLOCKED", "BLOCKED", 0, "blocked", engine)
        raise HTTPException(status_code=400, detail=str(err))

    # Require confirmation for UPDATE / DELETE unless confirmed
    if plan.requires_confirmation and not req.confirm_mutation:
        return ChatResponse(
            status="pending_confirmation",
            operation=plan.operation,
            explanation=f"Confirmation required before executing: {plan.explanation}",
            generated_sql=plan.sql,
            params=plan.params,
            engine_mode=plan.engine_mode,
            requires_confirmation=True,
            columns=[],
            rows=[],
            rows_affected=0,
            elapsed_ms=0.0,
        )

    try:
        cols, rows, affected, elapsed = execute_sql_query(plan.sql, plan.params, engine)
        log_audit(req.message, plan.sql, plan.operation, affected, "success", engine)
        return ChatResponse(
            status="executed",
            operation=plan.operation,
            explanation=plan.explanation,
            generated_sql=plan.sql,
            params=plan.params,
            engine_mode=plan.engine_mode,
            requires_confirmation=False,
            columns=cols,
            rows=rows,
            rows_affected=affected,
            elapsed_ms=elapsed,
        )
    except Exception as exc:
        log_audit(req.message, plan.sql, plan.operation, 0, "error", engine)
        raise HTTPException(status_code=400, detail=f"Database execution error: {exc}")
