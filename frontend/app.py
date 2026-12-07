import json
import os
from pathlib import Path

import httpx
import streamlit as st

API = os.getenv("RAG_API_URL", "http://127.0.0.1:8000")
REPORT = Path(os.getenv("RAG_EVALUATION_REPORT", "evaluation-report.json"))

st.set_page_config(page_title="RAG Knowledge Platform", page_icon="📚", layout="wide")
st.markdown(
    """<style>
    .block-container {max-width: 1120px; padding-top: 2.6rem;}
    div[data-testid="stMetric"] {padding: 1rem; border: 1px solid #49788066; border-radius: .6rem;}
    </style>""",
    unsafe_allow_html=True,
)


def auth_headers():
    token = st.session_state.get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def call(method, path, **kwargs):
    try:
        response = httpx.request(
            method, API + path, headers=auth_headers(), timeout=20, trust_env=False, **kwargs
        )
        if response.is_error:
            message = response.json().get("error", {}).get("message", "Request failed")
            if response.status_code == 401 and st.session_state.get("token"):
                st.session_state.clear()
                st.rerun()
            st.error(message)
            return None
        return True if response.status_code == 204 else response.json()
    except (httpx.HTTPError, ValueError):
        st.error("Could not reach the knowledge platform API.")
        return None


def sources(items):
    for i, item in enumerate(items, 1):
        location = [item["filename"], f"Version {item['version']}"]
        if item.get("page"):
            location.append(f"Page {item['page']}")
        if item.get("heading"):
            location.append(item["heading"])
        with st.expander(f"S{i} · " + " · ".join(location)):
            st.text(item["excerpt"])
            st.caption(f"Chunk {item['chunk_id']}")


def login():
    st.title("RAG Knowledge Platform")
    st.caption("Search your documents and check the sources behind each answer.")
    with st.form("auth"):
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        mode = st.radio("Account", ["Sign in", "Create an account"], horizontal=True)
        submit = st.form_submit_button("Continue", type="primary")
    if submit:
        endpoint = "login" if mode == "Sign in" else "register"
        result = call("POST", f"/v1/auth/{endpoint}", json={"email": email, "password": password})
        if result:
            st.session_state.token = result["access_token"]
            st.rerun()


def dashboard():
    st.title("Dashboard")
    usage = call("GET", "/v1/usage")
    if usage:
        for col, (key, title) in zip(
            st.columns(4),
            [
                ("knowledge_bases", "Knowledge bases"),
                ("documents", "Documents"),
                ("chunks", "Indexed chunks"),
                ("active_jobs", "Active ingestion jobs"),
            ],
            strict=True,
        ):
            col.metric(title, usage[key])
    ready = call("GET", "/ready")
    if ready:
        st.caption("Database ready")
    st.subheader("Recent conversations")
    for item in call("GET", "/v1/conversations", params={"limit": 5}) or []:
        st.text(item["title"])


def knowledge(bases):
    st.title("Knowledge bases")
    with st.form("base"):
        name = st.text_input("Knowledge base name")
        if st.form_submit_button("Create knowledge base") and name.strip():
            if call("POST", "/v1/knowledge-bases", json={"name": name}):
                st.rerun()
    if not bases:
        return
    selected = select_base(bases, "manage_base")
    with st.expander("Delete knowledge base"):
        if st.checkbox("Delete this knowledge base and its documents and conversations"):
            if st.button("Delete knowledge base"):
                if call("DELETE", f"/v1/knowledge-bases/{selected}"):
                    st.rerun()
    files = st.file_uploader(
        "Upload documents",
        type=["pdf", "txt", "md", "markdown", "docx", "csv", "html", "htm"],
        accept_multiple_files=True,
    )
    if st.button("Queue uploads", type="primary", disabled=not files):
        records = call(
            "POST",
            "/v1/documents",
            data={"kb_id": selected, **chunk_options()},
            files=[("files", (file.name, file.getvalue())) for file in files],
        )
        if records is not None:
            queued = sum(not entry["duplicate"] for entry in records)
            st.success(f"Queued {queued} document(s). Found {len(records) - queued} duplicate(s).")
    search = st.text_input("Search filenames")
    st.button("Refresh document status")
    docs = call("GET", "/v1/documents", params={"kb_id": selected, "search": search}) or []
    for doc in docs:
        name = doc["filename"]
        with st.expander(f"{name} · v{doc['version']} · {doc['status']}"):
            st.caption(f"{doc['file_type'].upper()} · {doc['chunks']} indexed chunks")
            if doc["error"]:
                st.warning(doc["error"])
            if st.button("Reindex", key=f"reindex-{doc['id']}"):
                if call("POST", f"/v1/documents/{doc['id']}/reindex", json=chunk_options()):
                    st.rerun()
            if st.checkbox("Confirm document deletion", key=f"confirm-{doc['id']}"):
                if st.button("Delete", key=f"delete-{doc['id']}"):
                    if call("DELETE", f"/v1/documents/{doc['id']}"):
                        st.rerun()


def select_base(items, key):
    names = {item["id"]: item["name"] for item in items}
    return st.selectbox("Knowledge base", list(names), format_func=names.__getitem__, key=key)


def chunk_options():
    return {
        key: st.session_state.get(key, value)
        for key, value in {
            "chunk_size": 400,
            "chunk_overlap": 60,
            "chunk_strategy": "recursive",
        }.items()
    }


def stream_query(payload):
    status = st.empty()
    answer_area = st.empty()
    accumulated = ""
    event = ""
    try:
        with httpx.stream(
            "POST",
            f"{API}/v1/query/stream",
            headers=auth_headers(),
            json=payload,
            timeout=180,
            trust_env=False,
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                if not line.startswith("data: "):
                    continue
                value = json.loads(line[6:])
                if event == "status":
                    status.info("Retrieving sources and generating an answer…")
                elif event == "delta":
                    status.empty()
                    accumulated += value["text"]
                    answer_area.text(accumulated)
                elif event == "error":
                    status.error(value["message"])
                    return None
                elif event == "answer":
                    status.empty()
                    return value
    except (httpx.HTTPError, ValueError):
        status.error("The query could not be completed.")
    return None


def render_answer(message):
    st.text(message["answer"])
    sources(message["citations"])
    if message["citations"]:
        columns = st.columns([1, 1, 6])
        for col, label, value in zip(columns[:2], ["Helpful", "Unhelpful"], [1, -1], strict=True):
            if col.button(label, key=f"{message['id']}-{value}"):
                if call(
                    "POST", "/v1/feedback", json={"message_id": message["id"], "rating": value}
                ):
                    col.caption("Saved")


def chat(bases, caps):
    st.title("Ask your documents")
    if not bases:
        st.info("Create a knowledge base and upload documents to start.")
        return
    kb = select_base(bases, "chat_base")
    items = call("GET", "/v1/conversations") or []
    titles = {item["id"]: item["title"] for item in items if item["kb_id"] == kb}
    options = [None, *titles]
    if "next_conversation" in st.session_state:
        new_id = st.session_state.pop("next_conversation")
        st.session_state.conversation = new_id if new_id in titles else None
    selected = st.selectbox(
        "Conversation", options, format_func=lambda id: titles.get(id, "New"), key="conversation"
    )
    if selected:
        if st.button("Delete conversation"):
            if call("DELETE", f"/v1/conversations/{selected}"):
                st.rerun()
        history = call("GET", f"/v1/conversations/{selected}")
        for message in (history or {}).get("messages", []):
            with st.chat_message("user"):
                st.text(message["question"])
            with st.chat_message("assistant"):
                render_answer(message)
    if question := st.chat_input("Ask a question", max_chars=1200):
        with st.chat_message("user"):
            st.text(question)
        payload = {
            "kb_id": kb,
            "conversation_id": selected,
            "question": question,
            "strategy": st.session_state.get("strategy", "hybrid"),
            "temperature": st.session_state.get("temperature", 0.1),
            "top_k": st.session_state.get("top_k", 5),
            "rerank": bool(caps.get("reranker")) and st.session_state.get("rerank", False),
            "model": caps.get("model"),
        }
        with st.chat_message("assistant"):
            result = stream_query(payload)
            if result:
                st.session_state.next_conversation = result["conversation_id"]
                st.rerun()


def preferences(caps):
    st.title("Settings")
    st.selectbox("LLM provider", [caps.get("provider", "ollama")], disabled=True)
    st.selectbox("Model", [caps.get("model", "Unavailable")], disabled=True)
    st.caption("The administrator configures the available provider and model.")
    st.slider(
        "Temperature", 0.0, 1.0, st.session_state.get("temperature", 0.1), key="temperature_widget"
    )
    st.slider("Top-k", 1, 15, st.session_state.get("top_k", 5), key="top_k_widget")
    st.selectbox(
        "Retrieval",
        ["hybrid", "semantic", "keyword"],
        index=["hybrid", "semantic", "keyword"].index(st.session_state.get("strategy", "hybrid")),
        key="strategy_widget",
    )
    st.checkbox(
        "Cross-encoder reranking",
        value=st.session_state.get("rerank", False),
        disabled=not caps.get("reranker"),
        key="rerank_widget",
    )
    size = st.slider(
        "Chunk size", 32, 500, st.session_state.get("chunk_size", 400), key="chunk_size_widget"
    )
    st.slider(
        "Chunk overlap",
        0,
        size - 1,
        min(st.session_state.get("chunk_overlap", 60), size - 1),
        key="chunk_overlap_widget",
    )
    st.selectbox(
        "Chunk strategy",
        ["recursive", "heading", "token", "fixed"],
        index=["recursive", "heading", "token", "fixed"].index(
            st.session_state.get("chunk_strategy", "recursive")
        ),
        key="chunk_strategy_widget",
    )
    for key in ["temperature", "top_k", "strategy", "rerank", *chunk_options()]:
        st.session_state[key] = st.session_state[f"{key}_widget"]


def evaluation():
    st.title("Evaluation")
    if not REPORT.is_file():
        st.info("No evaluation report is available. Run the benchmark to populate this view.")
        return
    try:
        report = json.loads(REPORT.read_text())
    except (OSError, ValueError):
        st.error("The evaluation report could not be read.")
        return
    st.dataframe(report.get("runs", []), width="stretch")


if not st.session_state.get("token"):
    login()
else:
    st.sidebar.title("Knowledge Platform")
    page = st.sidebar.radio(
        "Workspace",
        ["Dashboard", "Knowledge bases", "Chat", "Settings", "Evaluation"],
        label_visibility="collapsed",
    )
    if st.sidebar.button("Sign out"):
        st.session_state.clear()
        st.rerun()
    caps = call("GET", "/v1/capabilities") or {}
    if page == "Dashboard":
        dashboard()
    elif page in {"Knowledge bases", "Chat"}:
        bases = call("GET", "/v1/knowledge-bases", params={"limit": 100}) or []
        knowledge(bases) if page == "Knowledge bases" else chat(bases, caps)
    elif page == "Settings":
        preferences(caps)
    else:
        evaluation()
