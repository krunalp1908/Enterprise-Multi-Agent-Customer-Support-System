import hmac
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import db
from app.agents.workflow import (
    build_workflow,
    ensure_policy_indexed,
    postgres_checkpointer,
)
from app.config import settings
from app.observability import configure_tracing, traced


logger = logging.getLogger(__name__)
APP_DIR = Path(__file__).resolve().parent


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("message")
    @classmethod
    def normalize_message(cls, value: str) -> str:
        message = value.strip()
        if not message:
            raise ValueError("message must not be empty")
        return message

    @field_validator("thread_id")
    @classmethod
    def normalize_thread_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        thread_id = value.strip()
        if not thread_id:
            raise ValueError("thread_id must not be empty")
        return thread_id


class RefundDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved: bool


class RefundReviewResponse(BaseModel):
    thread_id: str
    request_id: str
    review_type: Literal["refund_approval", "return_review"]
    order_id: str
    customer: str | None
    amount: str
    order_status: str | None
    delivered: bool


class ChatHistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatHistoryResponse(BaseModel):
    thread_id: str
    messages: list[ChatHistoryMessage]


class ChatResponse(BaseModel):
    thread_id: str
    status: Literal["completed", "awaiting_human_review"]
    response: str
    route: str | None = None
    review_request_id: str | None = None


@asynccontextmanager
async def lifespan(application: FastAPI):
    db.init()
    ensure_policy_indexed()
    with postgres_checkpointer() as checkpointer:
        application.state.workflow = build_workflow(checkpointer)
        try:
            yield
        finally:
            application.state.workflow = None


def _get_workflow(request: Request) -> Any:
    graph = getattr(request.app.state, "workflow", None)
    if graph is None:
        raise HTTPException(status_code=503, detail="Workflow is not initialized")
    return graph


def _interrupt_payloads(snapshot: Any) -> list[dict[str, Any]]:
    payloads = []
    for pending in snapshot.interrupts:
        if not isinstance(pending.value, dict):
            raise RuntimeError("Workflow returned an invalid human-review interrupt")
        payloads.append(pending.value)
    return payloads


def _pending_review(
    graph: Any,
    config: dict[str, Any],
    request_id: str,
) -> dict[str, Any]:
    snapshot = graph.get_state(config)
    for payload in _interrupt_payloads(snapshot):
        if (
            payload.get("kind") == "refund_review"
            and payload.get("request_id") == request_id
        ):
            return payload
    raise HTTPException(status_code=409, detail="No matching pending refund review")


def _customer_response(
    result: dict[str, Any],
    thread_id: str,
) -> ChatResponse:
    interrupts = result.get("__interrupt__", ())
    if interrupts:
        payload = interrupts[0].value
        if not isinstance(payload, dict) or not isinstance(
            payload.get("request_id"), str
        ):
            raise RuntimeError("Workflow returned an invalid refund-review interrupt")

        response = "Your refund request has been submitted for human review."
        db.message(thread_id, "assistant", response)
        db.event(
            thread_id,
            "refund_review_requested",
            {
                "request_id": payload["request_id"],
                "order_id": payload.get("order_id"),
                "review_type": payload.get("review_type"),
            },
        )
        return ChatResponse(
            thread_id=thread_id,
            status="awaiting_human_review",
            response=response,
            route=result.get("route"),
            review_request_id=payload["request_id"],
        )

    response = result.get("response")
    if not isinstance(response, str) or not response.strip():
        raise RuntimeError("Workflow completed without a customer response")

    db.message(thread_id, "assistant", response)
    return ChatResponse(
        thread_id=thread_id,
        status="completed",
        response=response,
        route=result.get("route"),
    )


def _reviewer_authentication(
    x_reviewer_key: str | None = Header(default=None, alias="X-Reviewer-Key"),
) -> None:
    expected_key = settings.reviewer_api_key.strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="Refund review authentication is not configured",
        )
    if not x_reviewer_key or not hmac.compare_digest(x_reviewer_key, expected_key):
        raise HTTPException(status_code=401, detail="Invalid reviewer credentials")


def _chat_authentication(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    expected_key = settings.chat_api_key.strip()
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="Chat API authentication is not configured",
        )
    if not x_api_key or not hmac.compare_digest(x_api_key, expected_key):
        raise HTTPException(status_code=401, detail="Invalid API credentials")


def create_app() -> FastAPI:
    configure_tracing(
        settings.otel_exporter_otlp_endpoint,
        settings.otel_service_name,
    )
    application = FastAPI(
        title="Enterprise Multi-Agent Customer Support",
        lifespan=lifespan,
    )
    application.mount(
        "/static",
        StaticFiles(directory=str(APP_DIR / "static")),
        name="static",
    )

    @application.get("/", include_in_schema=False, response_class=FileResponse)
    def frontend() -> FileResponse:
        return FileResponse(APP_DIR / "templates" / "index.html")

    @application.get("/health")
    @traced("customer_support.http_health")
    def health(request: Request) -> dict[str, str]:
        _get_workflow(request)
        try:
            with db.connect() as connection:
                connection.execute("SELECT 1")
        except (psycopg.Error, ValueError) as error:
            logger.exception("Database health check failed")
            raise HTTPException(
                status_code=503,
                detail="Database is unavailable",
            ) from error
        return {"status": "ok"}

    @application.post(
        "/chat",
        response_model=ChatResponse,
        dependencies=[Depends(_chat_authentication)],
    )
    @traced("customer_support.http_chat")
    def chat(payload: ChatRequest, request: Request) -> ChatResponse:
        graph = _get_workflow(request)
        thread_id = payload.thread_id or str(uuid4())
        config = {"configurable": {"thread_id": thread_id}}

        if _interrupt_payloads(graph.get_state(config)):
            raise HTTPException(
                status_code=409,
                detail="Resolve the pending refund review before sending another message",
            )

        conversation_history = db.history(thread_id)
        db.message(thread_id, "user", payload.message)
        result = graph.invoke(
            {
                "thread_id": thread_id,
                "user_message": payload.message,
                "conversation_history": conversation_history,
            },
            config=config,
        )
        return _customer_response(result, thread_id)

    @application.get(
        "/chat/{thread_id}/history",
        response_model=ChatHistoryResponse,
        dependencies=[Depends(_chat_authentication)],
    )
    @traced("customer_support.http_chat_history")
    def get_chat_history(
        thread_id: str,
        limit: int = Query(default=50, ge=1, le=100),
    ) -> ChatHistoryResponse:
        return ChatHistoryResponse(
            thread_id=thread_id,
            messages=db.history(thread_id, limit=limit),
        )

    @application.get(
        "/chat/{thread_id}/refunds/{request_id}",
        response_model=RefundReviewResponse,
        dependencies=[Depends(_reviewer_authentication)],
    )
    @traced("customer_support.http_refund_review")
    def get_refund_review(
        thread_id: str,
        request_id: str,
        request: Request,
    ) -> RefundReviewResponse:
        graph = _get_workflow(request)
        config = {"configurable": {"thread_id": thread_id}}
        payload = _pending_review(graph, config, request_id)
        return RefundReviewResponse(
            thread_id=thread_id,
            request_id=request_id,
            review_type=payload["review_type"],
            order_id=payload["order_id"],
            customer=payload.get("customer"),
            amount=payload["amount"],
            order_status=payload.get("order_status"),
            delivered=payload["delivered"],
        )

    @application.post(
        "/chat/{thread_id}/refunds/{request_id}/decision",
        response_model=ChatResponse,
        dependencies=[Depends(_reviewer_authentication)],
    )
    @traced("customer_support.http_refund_decision")
    def decide_refund(
        thread_id: str,
        request_id: str,
        payload: RefundDecisionRequest,
        request: Request,
    ) -> ChatResponse:
        graph = _get_workflow(request)
        config = {"configurable": {"thread_id": thread_id}}
        _pending_review(graph, config, request_id)

        result = graph.invoke(
            Command(resume={"approved": payload.approved}),
            config=config,
        )
        response = _customer_response(result, thread_id)
        if response.status == "completed":
            db.event(
                thread_id,
                "refund_review_decided",
                {
                    "request_id": request_id,
                    "approved": payload.approved,
                    "decision": result.get("refund_decision"),
                },
            )
        return response

    return application


app = create_app()
