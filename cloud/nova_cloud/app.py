"""NOVA Cloud v1 HTTP API.

This first slice provides authenticated, bounded, streamed cloud chat. It does
not yet execute desktop actions or run autonomous coding jobs.
"""
import json
import os
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, model_validator

from nova_cloud.artifacts import (\n    ArtifactValidationError, build_document, build_pdf, build_presentation, build_spreadsheet,\n)\nfrom nova_cloud.auth import AuthenticationConfigurationError, authenticate_bearer\nfrom nova_cloud.gateway import GatewayNotConfigured, GatewayRequestError, stream_chat
from nova_cloud.orchestrator import PlanValidationError, plan_task

app = FastAPI(
    title="NOVA Cloud",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
bearer = HTTPBearer(auto_error=False)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=12000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_history(self):
        if self.messages[-1].role != "user":
            raise ValueError("The final message must be from the user.")
        total = sum(len(item.content) for item in self.messages)
        if total > 30000:
            raise ValueError("Conversation context exceeds the 30,000-character limit.")
        return self


class PlanRequest(BaseModel):
    task: str = Field(min_length=1, max_length=4000)


def require_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    supplied = credentials.credentials if credentials else ""
    try:
        return authenticate_bearer(supplied)
    except AuthenticationConfigurationError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="NOVA Cloud authentication is not configured safely.",
        ) from error
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


@app.get("/health")
def health():
    """Public liveness endpoint; never exposes secret/configuration values."""
    return {"service": "nova-cloud", "version": app.version, "status": "ok"}


@app.get("/v1/status")
def status_check(user: dict = Depends(require_user)):
    return {
        "service": "nova-cloud",
        "version": app.version,
        "user": {"id": user["sub"]},
        "auth_mode": user["auth_mode"],
        "chat_configured": bool(
            os.getenv("AI_GATEWAY_API_KEY", "").strip()
            and os.getenv("NOVA_MODEL", "").strip()
        ),
    }


@app.post("/v1/chat")
def chat(
    request: ChatRequest,
    _user: dict = Depends(require_user),
):
    messages = [item.model_dump() for item in request.messages]
    try:
        events = stream_chat(messages)
        # Force configuration checks before streaming headers are sent.
        first = next(events)
    except GatewayNotConfigured as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error

    def event_stream():
        yield first
        yield from events

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/v1/plan")
def create_plan(
    request: PlanRequest,
    _auth: bool = Depends(require_user),
):
    """Return a validated proposal; this endpoint never executes its steps."""
    try:
        return plan_task(request.task.strip())
    except GatewayNotConfigured as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from error
    except (GatewayRequestError, PlanValidationError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error),
        ) from error



ARTIFACT_BUILDERS = {
    "presentation": build_presentation,
    "document": build_document,
    "spreadsheet": build_spreadsheet,
    "pdf": build_pdf,
}
MAX_ARTIFACT_REQUEST_BYTES = 1_000_000


async def _read_bounded_json(request: Request) -> dict:
    """Read a JSON body with a hard streaming limit before parsing it."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="Content-Type must be application/json.")
    declared_length = request.headers.get("content-length")
    if declared_length:
        try:
            if int(declared_length) > MAX_ARTIFACT_REQUEST_BYTES:
                raise HTTPException(status_code=413, detail="Artifact specification is too large.")
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header.") from error

    chunks = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_ARTIFACT_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="Artifact specification is too large.")
        chunks.append(chunk)
    try:
        payload = json.loads(b"".join(chunks))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail="Request body must contain valid JSON.") from error
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="Artifact specification must be a JSON object.")
    return payload


@app.post("/v1/artifacts/{kind}")
async def create_artifact(
    kind: str,
    request: Request,
    _user: dict = Depends(require_user),
):
    """Generate a bounded office file in memory and return it as a download.

    No user-supplied code is executed and no artifact is persisted server-side.
    """
    builder = ARTIFACT_BUILDERS.get(kind)
    if builder is None:
        raise HTTPException(status_code=404, detail="Unsupported artifact type.")
    spec = await _read_bounded_json(request)
    try:
        artifact = builder(spec)
    except ArtifactValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    filename = artifact["filename"]
    return Response(
        content=artifact["content"],
        media_type=artifact["media_type"],
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(artifact["size_bytes"]),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
