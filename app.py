from uuid import UUID, uuid4

import psycopg
import streamlit as st

from agent_app.chat import ChatService
from agent_app.config import ConfigurationError, load_settings
from agent_app.gemini import GeminiModel
from agent_app.store import PostgresStore


@st.cache_resource
def init_service() -> ChatService:
    settings = load_settings()
    store = PostgresStore(settings.database_url)
    store.initialize()
    return ChatService(store, GeminiModel(settings.api_key, settings.model))


def selected_conversation() -> UUID:
    try:
        return UUID(st.query_params.get("conversation", ""))
    except ValueError:
        conversation_id = uuid4()
        st.query_params["conversation"] = str(conversation_id)
        return conversation_id


def queue_message() -> None:
    prompt = st.session_state.get("message", "")
    if prompt.strip():
        st.session_state["pending_message"] = (uuid4(), prompt)


def render_message(role: str, content: str) -> None:
    with st.chat_message(role):
        st.markdown(content)


def main() -> None:
    st.set_page_config(page_title="LLM Agent", page_icon="💬")
    st.title("LLM Agent")
    try:
        service = init_service()
        conversation_id = selected_conversation()
        if st.sidebar.button("New chat"):
            st.query_params["conversation"] = str(uuid4())
            st.rerun()
        pending = st.session_state.pop("pending_message", None)
        for message in service.store.messages(conversation_id):
            render_message(message.role, message.content)
        for turn in service.store.turns(conversation_id):
            if turn.error:
                st.error(turn.error)
            elif turn.status == "running":
                st.info("A previous reply has not finished. If it was interrupted, send the message again.")
        if pending:
            turn_id, prompt = pending
            render_message("user", prompt)
            with st.spinner("Waiting for Gemini…"):
                service.submit(conversation_id, turn_id, prompt)
            st.rerun()
        st.chat_input("Message the agent", key="message", on_submit=queue_message)
    except ConfigurationError as exc:
        st.error(str(exc))
    except psycopg.Error:
        st.error("Could not access PostgreSQL. Start it with docker compose up -d and reload.")


main()
