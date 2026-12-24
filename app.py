import os
from collections import defaultdict
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import streamlit as st

from agent_app.activity import ActivityEvent, redact
from agent_app.activity_view import activity_payload, activity_summaries
from agent_app.agent import Agent
from agent_app.calculator import CALCULATOR
from agent_app.chat import ChatService
from agent_app.config import ConfigurationError, load_settings
from agent_app.gemini import GeminiModel
from agent_app.store import PostgresStore
from agent_app.tools import ToolRegistry
from agent_app.ui import current_theme, inject_css, render_header, render_theme_toggle, render_live_status, render_welcome, sidebar_heading, timeline_html
from agent_app.web_page import WEB_PAGE
from agent_app.workspace import Workspace
from agent_app.stock_quote import quote_tool
from agent_app.web_search import search_tool


@st.cache_resource
def init_service() -> ChatService:
    settings = load_settings()
    store = PostgresStore(settings.database_url)
    store.initialize()
    workspace = Workspace(Path(os.environ.get("WORKSPACE_DIR") or "workspace"))
    tools = ToolRegistry([
        *workspace.tools(),
        CALCULATOR,
        search_tool(settings.web_search_backend, settings.tavily_api_key),
        WEB_PAGE,
        quote_tool(settings.quote_api_key),
    ])
    model = GeminiModel(settings.api_key, settings.model, timeout_seconds=settings.model_timeout)
    agent = Agent(
        model, tools, settings.max_model_calls, settings.max_tool_calls,
        model_timeout=settings.model_timeout, tool_timeout=settings.tool_timeout,
        context_bytes=settings.context_bytes, max_parallel_tools=settings.max_parallel_tools,
    )
    return ChatService(store, agent, secrets=tuple(item for item in (settings.api_key, settings.database_url, settings.quote_api_key, settings.tavily_api_key) if item))


def selected_conversation() -> UUID:
    try:
        return UUID(st.query_params.get("conversation", ""))
    except ValueError:
        conversation_id = uuid4()
        st.query_params["conversation"] = str(conversation_id)
        return conversation_id


def chat_title(text: str, limit: int = 40) -> str:
    cleaned = " ".join(text.split()) or "Untitled chat"
    return cleaned if len(cleaned) <= limit else f"{cleaned[:limit - 1]}…"


def render_chat_list(service: ChatService, current: UUID) -> None:
    confirming = st.session_state.get("confirm_delete")
    for chat in service.store.conversations():
        label = chat_title(redact(chat.title, service.secrets))
        selected = chat.id == current
        if confirming == chat.id:
            st.sidebar.caption(f"Delete this chat? “{label}”")
            confirm, cancel = st.sidebar.columns(2)
            if confirm.button("Delete", key=f"confirm-delete-{chat.id}", type="primary", use_container_width=True):
                delete_chat(service, chat.id, current)
            if cancel.button("Cancel", key=f"cancel-delete-{chat.id}", use_container_width=True):
                st.session_state.pop("confirm_delete", None)
                st.rerun()
            continue
        title, delete = st.sidebar.columns([0.82, 0.18], vertical_alignment="center")
        if title.button(
            label, key=f"chat-{chat.id}", help=label, disabled=selected, use_container_width=True,
            type="primary" if selected else "secondary",
        ):
            st.query_params["conversation"] = str(chat.id)
            st.rerun()
        if delete.button("✕", key=f"delete-{chat.id}", help="Delete chat", use_container_width=True):
            st.session_state["confirm_delete"] = chat.id
            st.rerun()


def delete_chat(service: ChatService, chat_id: UUID, current: UUID) -> None:
    try:
        service.store.delete_conversation(chat_id)
    except ValueError:
        st.session_state.pop("confirm_delete", None)
        st.sidebar.warning("This chat has a turn that is still running, so it can't be deleted yet.")
        return
    st.session_state.pop("confirm_delete", None)
    if chat_id == current:
        st.query_params["conversation"] = str(uuid4())
    st.rerun()


def queue_message() -> None:
    prompt = st.session_state.get("message", "")
    if prompt.strip():
        st.session_state["pending_message"] = (uuid4(), prompt)


def render_message(role: str, content: str) -> None:
    with st.chat_message(role):
        st.markdown(content)


def activity_label(event: ActivityEvent) -> str:
    if event.kind == "model_request":
        return f"Model request {event.details['step']}"
    if event.kind == "model_response":
        return f"Model response {event.details['step']}"
    if event.kind == "tool_call":
        return f"Tool call · {event.details['name']}"
    return f"Tool result · {event.details['name']}"


def render_activity(events: list[ActivityEvent]) -> None:
    if not events:
        return
    with st.expander("Agent activity", expanded=False):
        st.markdown(timeline_html(activity_summaries(events)), unsafe_allow_html=True)
        st.caption("Full event details")
        st.json(activity_payload(events), expanded=False)


def main() -> None:
    st.set_page_config(page_title="LLM Agent", page_icon="✦")
    theme = current_theme()
    inject_css(theme)
    render_header()
    try:
        service = init_service()
        conversation_id = selected_conversation()
        if st.sidebar.button("＋ New chat", key="new-chat", type="primary", use_container_width=True):
            st.query_params["conversation"] = str(uuid4())
            st.rerun()
        sidebar_heading("Recent chats")
        render_chat_list(service, conversation_id)
        render_theme_toggle(theme)
        pending = st.session_state.pop("pending_message", None)
        messages_by_turn = defaultdict(list)
        for message in service.store.messages(conversation_id):
            messages_by_turn[message.turn_id].append(message)
        events_by_turn = defaultdict(list)
        for event in service.store.activity(conversation_id):
            events_by_turn[event.turn_id].append(event)
        turns = service.store.turns(conversation_id)
        if not turns and not pending:
            render_welcome()
        for turn in turns:
            for message in messages_by_turn[turn.id]:
                render_message(message.role, message.content)
            render_activity(events_by_turn[turn.id])
            if turn.error:
                st.error(turn.error)
            elif turn.status == "running":
                if service.is_active(turn.id):
                    render_live_status(st, "This turn is still running. Reload to check its status.")
                else:
                    st.warning("This turn was interrupted. Open Agent activity to see completed steps, or send the message again to retry.")
        if pending:
            turn_id, prompt = pending
            render_message("user", redact(prompt, service.secrets))
            progress = st.empty()
            render_live_status(progress, "Waiting for Gemini…")
            service.submit(
                conversation_id, turn_id, prompt,
                on_activity=lambda event: render_live_status(progress, activity_label(event)),
            )
            st.rerun()
        st.chat_input("Message the agent", key="message", on_submit=queue_message)
    except ConfigurationError as exc:
        st.error(str(exc))
    except psycopg.Error:
        st.error("Could not access PostgreSQL. Start it with docker compose up -d and reload.")


main()
