"""AI Coach routes (/api/v1/ai): conversations, streamed replies, and confirming or rejecting proposed changes."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..database import get_db
from ..domain.account import account_output_length
from ..domain.proposals import apply_proposal
from ..models import AIChangeProposal, AIConversation, AIMessage, AIOutputLength
from ..schemas import AIConversationIn, AIMessageIn, AIRetryIn
from ..serializers import ai_conversation_out, ai_proposal_out, saved_response
from .dependencies import ActorContext, get_actor_context

router = APIRouter()


@router.post("/api/v1/ai/conversations")
def create_ai_conversation(payload: AIConversationIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    item = AIConversation(owner_email=actor.owner_email, title=payload.title.strip())
    db.add(item); db.commit(); db.refresh(item)
    return saved_response(ai_conversation_out(item))


@router.get("/api/v1/ai/conversations")
def list_ai_conversations(actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    items = db.scalars(select(AIConversation).order_by(AIConversation.updated_at.desc())).all()
    return [ai_conversation_out(item, include_messages=False) for item in items]


@router.get("/api/v1/ai/conversations/{conversation_id}")
def get_ai_conversation(conversation_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    item = db.get(AIConversation, conversation_id)
    if not item: raise HTTPException(404, "Conversation not found")
    return ai_conversation_out(item)


@router.delete("/api/v1/ai/conversations/{conversation_id}")
def delete_ai_conversation(conversation_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    item = db.get(AIConversation, conversation_id)
    if not item: raise HTTPException(404, "Conversation not found")
    if item.status == "generating": raise HTTPException(409, "Conversation is generating a response")
    db.delete(item); db.commit()
    return {"deleted": True, "saved": True}


def _sse(payload: dict) -> str:
    return f"event: {payload['type']}\ndata: {json.dumps(payload, default=str)}\n\n"


def _stream_coach_reply(conversation_id: int, user_message_id: int, owner_email: str, output_length: AIOutputLength) -> StreamingResponse:
    """Stream the Coach's reply to a saved user message as Server-Sent Events."""
    from ..chatBot import begin_cancel_scope, end_cancel_scope, stream_coach_turn
    cancel_event = begin_cancel_scope(conversation_id)
    def events():
        try:
            for event in stream_coach_turn(conversation_id, user_message_id, owner_email, cancel_event.is_set, output_length=output_length):
                yield _sse(event)
        finally:
            end_cancel_scope(conversation_id, cancel_event)
    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/v1/ai/conversations/{conversation_id}/messages")
def create_ai_message(conversation_id: int, payload: AIMessageIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(503, "AI coach is not configured")
    conversation = db.get(AIConversation, conversation_id)
    if not conversation: raise HTTPException(404, "Conversation not found")
    if conversation.status == "generating":
        if conversation.updated_at and datetime.utcnow() - conversation.updated_at < timedelta(minutes=5): raise HTTPException(409, "Conversation is already generating a response")
    output_length = account_output_length(db, actor.owner_email)
    question = payload.content.strip()
    metadata = {}
    if payload.health_context is not None:
        metadata["health_context"] = payload.health_context.model_dump(mode="json", exclude_unset=True)
    message = AIMessage(conversation_id=conversation.id, role="user", content=question, status="completed",
                        provider_metadata=json.dumps(metadata))
    db.add(message); conversation.status = "generating"; conversation.updated_at = datetime.utcnow()
    if conversation.title == "New conversation": conversation.title = question[:80]
    db.commit(); db.refresh(message)
    persisted_conversation_id, persisted_message_id = conversation.id, message.id
    db.close()
    return _stream_coach_reply(persisted_conversation_id, persisted_message_id, actor.owner_email, output_length)


@router.post("/api/v1/ai/conversations/{conversation_id}/retry")
def retry_ai_message(conversation_id: int, payload: AIRetryIn, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(503, "AI coach is not configured")
    conversation = db.get(AIConversation, conversation_id)
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    if conversation.status == "generating" and conversation.updated_at and datetime.utcnow() - conversation.updated_at < timedelta(minutes=5):
        raise HTTPException(409, "Conversation is already generating a response")
    latest_user = db.scalar(select(AIMessage).where(AIMessage.conversation_id == conversation_id, AIMessage.role == "user").order_by(AIMessage.id.desc()))
    latest_assistant = db.scalar(select(AIMessage).where(AIMessage.conversation_id == conversation_id, AIMessage.role == "assistant").order_by(AIMessage.id.desc()))
    if not latest_user or latest_user.id != payload.user_message_id or not latest_assistant or latest_assistant.id < latest_user.id or latest_assistant.status not in ("failed", "interrupted"):
        raise HTTPException(409, "Only the latest failed response can be retried")
    output_length = account_output_length(db, actor.owner_email)
    conversation.status = "generating"; conversation.updated_at = datetime.utcnow()
    db.commit(); db.close()
    return _stream_coach_reply(conversation_id, payload.user_message_id, actor.owner_email, output_length)


@router.post("/api/v1/ai/conversations/{conversation_id}/cancel")
def cancel_ai_message(conversation_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    conversation = db.get(AIConversation, conversation_id)
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    if conversation.status != "generating":
        return {"cancel_requested": False}
    from ..chatBot import request_cancel
    return {"cancel_requested": request_cancel(conversation_id)}


@router.post("/api/v1/ai/proposals/{proposal_id}/confirm")
def confirm_ai_proposal(proposal_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    proposal = db.get(AIChangeProposal, proposal_id)
    conversation = db.get(AIConversation, proposal.conversation_id) if proposal else None
    if not proposal or not conversation: raise HTTPException(404, "Proposal not found")
    if proposal.status == "applied": return saved_response(ai_proposal_out(proposal))
    if proposal.status != "pending": raise HTTPException(409, f"Proposal is {proposal.status}")
    claimed = db.execute(update(AIChangeProposal).where(AIChangeProposal.id == proposal_id,
        AIChangeProposal.status == "pending").values(status="applying"),
        execution_options={"synchronize_session": False}).rowcount
    if not claimed:
        db.rollback()
        db.refresh(proposal)
        if proposal.status == "applied":
            return saved_response(ai_proposal_out(proposal))
        raise HTTPException(409, f"Proposal is {proposal.status}")
    try:
        apply_proposal(proposal, db)
        proposal.status = "applied"; proposal.resolved_at = datetime.utcnow(); db.commit(); db.refresh(proposal)
        return saved_response(ai_proposal_out(proposal))
    except HTTPException:
        db.rollback(); raise
    except (ValueError, TypeError) as exc:
        db.rollback(); raise HTTPException(422, f"Invalid proposal: {exc}") from exc


@router.post("/api/v1/ai/proposals/{proposal_id}/reject")
def reject_ai_proposal(proposal_id: int, actor: ActorContext = Depends(get_actor_context), db: Session = Depends(get_db)):
    proposal = db.get(AIChangeProposal, proposal_id)
    conversation = db.get(AIConversation, proposal.conversation_id) if proposal else None
    if not proposal or not conversation: raise HTTPException(404, "Proposal not found")
    if proposal.status == "rejected": return saved_response(ai_proposal_out(proposal))
    if proposal.status != "pending": raise HTTPException(409, f"Proposal is {proposal.status}")
    claimed = db.execute(update(AIChangeProposal).where(AIChangeProposal.id == proposal_id,
        AIChangeProposal.status == "pending").values(status="rejected", resolved_at=datetime.utcnow()),
        execution_options={"synchronize_session": False}).rowcount
    if not claimed:
        db.rollback()
        db.refresh(proposal)
        if proposal.status == "rejected":
            return saved_response(ai_proposal_out(proposal))
        raise HTTPException(409, f"Proposal is {proposal.status}")
    db.commit(); db.refresh(proposal)
    return saved_response(ai_proposal_out(proposal))
