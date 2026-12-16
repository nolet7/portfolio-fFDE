import json
import logging
import os
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from app.auth import Actor, identity
from app.engine import answer

REPORTS = Path(__file__).resolve().parents[1] / "data" / "reports.json"
app = FastAPI(title="Northstar Financial Report Analyzer")
logger = logging.getLogger("uvicorn.error")


class Question(BaseModel):
    question: str = Field(min_length=4, max_length=500, pattern=r"\S")


@app.get("/")
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"))


@app.get("/health")
def health():
    try:
        reports = json.loads(REPORTS.read_text())
        if not isinstance(reports, list) or not reports:
            raise ValueError("Report index is empty.")
    except (OSError, ValueError):
        return JSONResponse({"status": "unavailable"}, 503)
    return {"status": "ready"}


@app.post("/ask")
def ask(body: Question, actor: Actor = Depends(identity)):
    correlation = uuid4().hex
    try:
        result = answer(body.question, json.loads(REPORTS.read_text()), actor.tenant)
    except (OSError, ValueError, KeyError):
        return JSONResponse({"status": "unavailable", "request_id": correlation}, 503)
    model_url = os.getenv("OLLAMA_URL")
    if model_url and result["status"] == "answered":
        try:
            response = httpx.post(f"{model_url}/api/chat", timeout=6, json={
                "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
                "stream": False,
                "messages": [
                    {"role": "system", "content": "Suggest one short follow-up question using this report evidence. Return only a question without financial figures."},
                    {"role": "user", "content": json.dumps(result["sources"])},
                ],
            })
            response.raise_for_status()
            text = response.json()["message"]["content"].strip()
            if len(text) <= 200 and text.endswith("?"):
                result["model_suggestion"] = text
        except (httpx.HTTPError, ValueError, KeyError, AttributeError, TypeError):
            logger.info("optional_model_unavailable request_id=%s", correlation)
    logger.info("financial_query request_id=%s outcome=%s citations=%d", correlation, result["status"], len(result["sources"]))
    return result | {"request_id": correlation}
