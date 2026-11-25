"""NOVA Cloud v1 HTTP API.

This first slice provides authenticated, bounded, streamed cloud chat. It does
not yet execute desktop actions or run autonomous coding jobs.
"""
import json
import os
from typing import Literal
import hmac

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, model_validator

from nova_cloud.artifacts import (
    ArtifactValidationError, build_document, build_pdf, build_presentation, build_spreadsheet,
)
from nova_cloud.auth import AuthenticationConfigurationError, authenticate_bearer
from nova_cloud.gateway import GatewayNotConfigured, GatewayRequestError, stream_chat
from nova_cloud.orchestrator import PlanValidationError, plan_task
from nova_cloud.research import ResearchNotConfigured, ResearchUnavailable, search_public_web
from nova_cloud.worker_queue import (
    QueueConflict, QueueNotConfigured, approve_reviewed_plan, claim_next_task,
    acknowledge_cancellation, finish_task, heartbeat_task, save_reviewed_plan,
)
from nova_cloud.worker_runtime import execute_claimed_step
from nova_cloud.workspace_tools import WorkspaceToolError
from nova_cloud.task_store import (
    TaskConflict, TaskNotFound, TaskStoreNotConfigured,
    cancel_task, create_task, get_task, list_tasks,
    list_pending_deliveries, acknowledge_task_delivery,
)
from nova_cloud.project_archive import build_project_archive
from nova_cloud.project_templates import build_project_scaffold
from nova_cloud.workspace_store import (
    WorkspaceNotFound, WorkspaceQuotaExceeded, WorkspaceStoreNotConfigured,
    create_project, get_project, list_projects,
)
from nova_cloud.workspaces import WorkspaceValidationError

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


class ResearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=6, ge=1, le=10)


class CreateTaskRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)


class ReviewedPlanRequest(BaseModel):
    plan: dict


class ApprovePlanRequest(BaseModel):
    plan_hash: str = Field(min_length=64, max_length=64)


class WorkerClaimRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100)
    lease_seconds: int = Field(default=90, ge=15, le=300)


class WorkerStepRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100)


class WorkerHeartbeatRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100)
    progress: int = Field(ge=0, le=99)
    message: str = Field(min_length=1, max_length=300)
    lease_seconds: int = Field(default=90, ge=15, le=300)


class WorkerFinishRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100)
    result_summary: str = Field(min_length=1, max_length=1000)


class WorkerCancelAckRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=100)
    message: str = Field(default="Worker stopped at a safe checkpoint.", min_length=1, max_length=300)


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


@app.post("/v1/research")
def research_public_web(
    request: ResearchRequest,
    _user: dict = Depends(require_user),
):
    """Search public web sources through NOVA's configured SearXNG instance."""
    try:
        return search_public_web(request.query, request.limit)
    except ResearchNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ResearchUnavailable as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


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



@app.post("/v1/tasks", status_code=status.HTTP_201_CREATED)
def submit_task(
    request: CreateTaskRequest,
    user: dict = Depends(require_user),
):
    """Save a task request in NOVA's durable control-plane ledger.

    This endpoint deliberately does not start a worker or execute the request.
    """
    try:
        return create_task(user["sub"], request.goal)
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except TaskConflict as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/v1/tasks")
def task_history(
    limit: int = 50,
    user: dict = Depends(require_user),
):
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 100.")
    try:
        return {"tasks": list_tasks(user["sub"], limit)}
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/v1/tasks/{task_id}")
def task_detail(
    task_id: str,
    user: dict = Depends(require_user),
):
    if len(task_id) > 36:
        raise HTTPException(status_code=404, detail="Task was not found.")
    try:
        return get_task(user["sub"], task_id)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/v1/deliveries")
def pending_task_deliveries(
    limit: int = 10,
    user: dict = Depends(require_user),
):
    """List completed project deliveries not yet acknowledged by this desktop."""
    if not 1 <= limit <= 50:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 50.")
    try:
        return {"deliveries": list_pending_deliveries(user["sub"], limit)}
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/v1/tasks/{task_id}/delivery/ack")
def acknowledge_delivery(
    task_id: str,
    user: dict = Depends(require_user),
):
    if len(task_id) > 36:
        raise HTTPException(status_code=404, detail="Task was not found.")
    try:
        return acknowledge_task_delivery(user["sub"], task_id)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except TaskConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/v1/tasks/{task_id}/cancel")
def stop_task(
    task_id: str,
    user: dict = Depends(require_user),
):
    if len(task_id) > 36:
        raise HTTPException(status_code=404, detail="Task was not found.")
    try:
        return cancel_task(user["sub"], task_id)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except TaskConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


def require_worker(worker_token: str | None = Header(default=None, alias="X-NOVA-Worker-Token")):
    expected = os.getenv("NOVA_WORKER_TOKEN", "").strip()
    if len(expected) < 32 or not worker_token or not hmac.compare_digest(worker_token, expected):
        raise HTTPException(status_code=401, detail="Worker authentication required.")
    return True


@app.post("/v1/tasks/{task_id}/plan")
def attach_reviewed_plan(
    task_id: str,
    request: ReviewedPlanRequest,
    user: dict = Depends(require_user),
):
    """Validate and save a plan for the user to inspect; never executes it."""
    if len(task_id) > 36:
        raise HTTPException(status_code=404, detail="Task was not found.")
    try:
        task = get_task(user["sub"], task_id)
        from nova_cloud.orchestrator import validate_plan
        validated = validate_plan(json.dumps(request.plan), task["goal"])
        return save_reviewed_plan(user["sub"], task_id, validated)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except (PlanValidationError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except QueueConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/v1/tasks/{task_id}/approve")
def approve_task_plan(
    task_id: str,
    request: ApprovePlanRequest,
    user: dict = Depends(require_user),
):
    if len(task_id) > 36:
        raise HTTPException(status_code=404, detail="Task was not found.")
    try:
        return approve_reviewed_plan(user["sub"], task_id, request.plan_hash)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except QueueConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/v1/worker/claim")
def worker_claim(
    request: WorkerClaimRequest,
    _worker: bool = Depends(require_worker),
):
    try:
        return {"task": claim_next_task(request.worker_id, request.lease_seconds)}
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/v1/worker/{task_id}/heartbeat")
def worker_heartbeat(
    task_id: str,
    request: WorkerHeartbeatRequest,
    _worker: bool = Depends(require_worker),
):
    try:
        return heartbeat_task(
            request.worker_id, task_id, request.progress, request.message, request.lease_seconds
        )
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except QueueConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/v1/worker/{task_id}/steps/{step_id}/execute")
def worker_execute_step(
    task_id: str,
    step_id: int,
    request: WorkerStepRequest,
    _worker: bool = Depends(require_worker),
):
    """Execute one typed step from an approved task under its active worker lease."""
    if len(task_id) > 36:
        raise HTTPException(status_code=404, detail="Task was not found.")
    try:
        return execute_claimed_step(request.worker_id, task_id, step_id)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except QueueConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except WorkspaceToolError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except WorkspaceStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except WorkspaceQuotaExceeded as error:
        raise HTTPException(status_code=429, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/v1/worker/{task_id}/finish")
def worker_finish(
    task_id: str,
    request: WorkerFinishRequest,
    _worker: bool = Depends(require_worker),
):
    try:
        return finish_task(request.worker_id, task_id, request.result_summary)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except QueueConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.post("/v1/worker/{task_id}/cancelled")
def worker_cancelled(
    task_id: str,
    request: WorkerCancelAckRequest,
    _worker: bool = Depends(require_worker),
):
    try:
        return acknowledge_cancellation(request.worker_id, task_id, request.message)
    except TaskNotFound as error:
        raise HTTPException(status_code=404, detail="Task was not found.") from error
    except QueueConflict as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except TaskStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


ARTIFACT_BUILDERS = {
    "presentation": build_presentation,
    "document": build_document,
    "spreadsheet": build_spreadsheet,
    "pdf": build_pdf,
}
MAX_ARTIFACT_REQUEST_BYTES = 1_000_000


async def _read_bounded_json(request: Request, max_bytes: int = MAX_ARTIFACT_REQUEST_BYTES) -> dict:
    """Read a JSON body with a hard streaming limit before parsing it."""
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise HTTPException(status_code=415, detail="Content-Type must be application/json.")
    declared_length = request.headers.get("content-length")
    if declared_length:
        try:
            if int(declared_length) > max_bytes:
                raise HTTPException(status_code=413, detail="Artifact specification is too large.")
        except ValueError as error:
            raise HTTPException(status_code=400, detail="Invalid Content-Length header.") from error

    chunks = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail="Artifact specification is too large.")
        chunks.append(chunk)
    try:
        payload = json.loads(b"".join(chunks))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=400, detail="Request body must contain valid JSON.") from error
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="Artifact specification must be a JSON object.")
    return payload


MAX_PROJECT_REQUEST_BYTES = 9_000_000


@app.post("/v1/projects")
async def save_project(
    request: Request,
    user: dict = Depends(require_user),
):
    """Persist a validated, user-scoped project manifest; never execute it."""
    payload = await _read_bounded_json(request, MAX_PROJECT_REQUEST_BYTES)
    try:
        return create_project(user["sub"], payload)
    except WorkspaceValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except WorkspaceStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except WorkspaceQuotaExceeded as error:
        raise HTTPException(status_code=429, detail=str(error)) from error


@app.post("/v1/projects/scaffold")
async def scaffold_project(
    request: Request,
    user: dict = Depends(require_user),
):
    """Create a deterministic starter project from a bounded, typed specification."""
    payload = await _read_bounded_json(request, 64_000)
    try:
        manifest = build_project_scaffold(payload)
        return create_project(user["sub"], {
            "project_name": manifest["project_name"],
            "files": manifest["files"],
        })
    except WorkspaceValidationError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except WorkspaceStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except WorkspaceQuotaExceeded as error:
        raise HTTPException(status_code=429, detail=str(error)) from error


@app.get("/v1/projects")
def projects(
    limit: int = 50,
    user: dict = Depends(require_user),
):
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 100.")
    try:
        return {"projects": list_projects(user["sub"], limit)}
    except WorkspaceStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/v1/projects/{project_id}")
def project_detail(
    project_id: str,
    user: dict = Depends(require_user),
):
    if len(project_id) > 36:
        raise HTTPException(status_code=404, detail="Project was not found.")
    try:
        return get_project(user["sub"], project_id)
    except WorkspaceNotFound as error:
        raise HTTPException(status_code=404, detail="Project was not found.") from error
    except WorkspaceStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get("/v1/projects/{project_id}/download")
def download_project(
    project_id: str,
    user: dict = Depends(require_user),
):
    """Download the authenticated user's validated project as a ZIP archive."""
    if len(project_id) > 36:
        raise HTTPException(status_code=404, detail="Project was not found.")
    try:
        filename, content = build_project_archive(user["sub"], project_id)
    except WorkspaceNotFound as error:
        raise HTTPException(status_code=404, detail="Project was not found.") from error
    except WorkspaceStoreNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

    return Response(
        content=content,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Content-Length": str(len(content)),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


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
