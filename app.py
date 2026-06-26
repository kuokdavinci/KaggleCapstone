from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from agent.consultant_agent import AgentState, ConsultantAgent

load_dotenv()

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "5"))
UPLOAD_DIR = Path("tmp_uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

st.set_page_config(page_title="Business Reconciliation Consultant Agent", layout="wide")
st.title("Business Reconciliation Consultant Agent")
st.caption("Streamlit UI -> Consultant Agent -> MCP Client -> MCP Server -> Pandas tools over local CSV files")
st.info("The agent attempts MCP stdio transport first. If stdio is unavailable in this environment, it falls back to an in-memory MCP session so tool execution still goes through the MCP server.")


def init_state() -> None:
    if "agent" not in st.session_state:
        st.session_state.agent = ConsultantAgent()
    if "agent_state" not in st.session_state:
        st.session_state.agent_state = AgentState()
    if "console_messages" not in st.session_state:
        st.session_state.console_messages = []


def save_upload(uploaded_file, prefix: str) -> str:
    if uploaded_file is None:
        raise ValueError("No file uploaded.")
    if not uploaded_file.name.lower().endswith(".csv"):
        raise ValueError("Only CSV files are allowed.")
    size_mb = uploaded_file.size / (1024 * 1024)
    if size_mb > MAX_UPLOAD_MB:
        raise ValueError(f"File exceeds {MAX_UPLOAD_MB} MB.")
    target = UPLOAD_DIR / f"{prefix}_{uploaded_file.name}"
    target.write_bytes(uploaded_file.getbuffer())
    return str(target.resolve())


def set_sample_files() -> None:
    base = Path("sample_data")
    state: AgentState = st.session_state.agent_state
    state.internal_file_path = str((base / "internal.csv").resolve())
    state.partner_file_path = str((base / "partner.csv").resolve())


def render_mapping_editor(mapping: dict[str, Any] | None, internal_schema: dict[str, Any] | None, partner_schema: dict[str, Any] | None) -> None:
    if not mapping or not internal_schema or not partner_schema:
        return

    st.subheader("Suggested Mapping")
    fields = ["transaction_id", "amount", "status", "timestamp"]
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "field": field,
                    "internal": mapping[field].get("internal"),
                    "partner": mapping[field].get("partner"),
                    "confidence": mapping[field].get("confidence"),
                    "internal_reasoning": mapping[field].get("reasoning", {}).get("internal"),
                    "partner_reasoning": mapping[field].get("reasoning", {}).get("partner"),
                }
                for field in fields
            ]
        ),
        use_container_width=True,
    )
    updated_mapping = {}
    col1, col2 = st.columns(2)
    with col1:
        internal_columns = internal_schema["columns"]
        for field in fields:
            payload = mapping[field]
            index = internal_columns.index(payload["internal"]) if payload.get("internal") in internal_columns else 0
            selected = st.selectbox(f"Internal {field}", internal_columns, index=index, key=f"int_{field}")
            updated_mapping.setdefault(field, {})["internal"] = selected
    with col2:
        partner_columns = partner_schema["columns"]
        for field in fields:
            payload = mapping[field]
            index = partner_columns.index(payload["partner"]) if payload.get("partner") in partner_columns else 0
            selected = st.selectbox(f"Partner {field}", partner_columns, index=index, key=f"part_{field}")
            updated_mapping.setdefault(field, {})["partner"] = selected

    if st.button("Accept Mapping"):
        for field in fields:
            updated_mapping[field]["confidence"] = mapping[field].get("confidence", 0.0)
            updated_mapping[field]["reasoning"] = mapping[field].get("reasoning", {})
        st.session_state.agent_state.mapping = updated_mapping
        st.success("Mapping accepted.")


def show_tool_logs(state: AgentState) -> None:
    st.subheader("Tool Call Logs")
    if not state.tool_logs:
        st.info("No tool calls yet.")
        return
    for entry in reversed(state.tool_logs):
        with st.expander(f"{entry.timestamp} | {entry.tool_name} | {'success' if entry.success else 'failed'}"):
            st.json(
                {
                    "input_summary": entry.input_summary,
                    "output_summary": entry.output_summary,
                }
            )


def show_results(state: AgentState) -> None:
    if state.reconciliation_result:
        st.subheader("Reconciliation Metrics")
        metrics = state.reconciliation_result["metrics"]
        cols = st.columns(4)
        metric_items = list(metrics.items())
        for idx, (key, value) in enumerate(metric_items):
            cols[idx % 4].metric(key, value)

        result_path = state.reconciliation_result["result_file_path"]
        st.subheader("Result Table")
        df = pd.read_csv(result_path)
        st.dataframe(df.head(50), use_container_width=True)
        st.download_button("Download Result CSV", data=Path(result_path).read_bytes(), file_name=Path(result_path).name, mime="text/csv")

    if state.mismatch_analysis:
        st.subheader("Mismatch Analysis")
        st.json(state.mismatch_analysis)

    if state.action_plan:
        st.subheader("Final Business Report")
        st.json(state.action_plan)


init_state()
agent: ConsultantAgent = st.session_state.agent
state: AgentState = st.session_state.agent_state

with st.sidebar:
    st.header("Configuration")
    st.write("`OPENAI_API_KEY` is optional. The app works with deterministic fallback if it is not set.")
    st.write(f"Max upload size: {MAX_UPLOAD_MB} MB")
    if st.button("Load Sample Data"):
        set_sample_files()
        st.success("Sample data loaded.")

st.subheader("1. Upload Internal and Partner CSV Files")
col1, col2 = st.columns(2)
with col1:
    internal_upload = st.file_uploader("Internal CSV", type=["csv"], key="internal")
    if internal_upload is not None:
        try:
            state.internal_file_path = save_upload(internal_upload, "internal")
            st.success("Internal file saved.")
        except Exception as exc:
            st.error(str(exc))
with col2:
    partner_upload = st.file_uploader("Partner CSV", type=["csv"], key="partner")
    if partner_upload is not None:
        try:
            state.partner_file_path = save_upload(partner_upload, "partner")
            st.success("Partner file saved.")
        except Exception as exc:
            st.error(str(exc))

st.subheader("2. File Inspection")
inspect_cols = st.columns(2)
if inspect_cols[0].button("Inspect Files"):
    try:
        message = agent.inspect_files(state)
        st.session_state.console_messages.append(("agent", message))
    except Exception as exc:
        st.error(str(exc))
if state.internal_schema:
    inspect_cols[0].write("Internal File")
    inspect_cols[0].json(state.internal_schema)
if state.partner_schema:
    inspect_cols[1].write("Partner File")
    inspect_cols[1].json(state.partner_schema)

st.subheader("3. Mapping Suggestion")
if st.button("Suggest Mapping"):
    try:
        message = agent.suggest_mapping(state)
        st.session_state.console_messages.append(("agent", message))
    except Exception as exc:
        st.error(str(exc))
render_mapping_editor(state.mapping, state.internal_schema, state.partner_schema)

st.subheader("4. Agent Console")
st.write("Examples: `Inspect these files`, `Suggest mapping`, `Run reconciliation`, `Explain transaction TXN001`, `What should I do next?`")
console_input = st.text_input("Ask the consultant agent", key="console_input")
if st.button("Send to Agent"):
    if console_input.strip():
        st.session_state.console_messages.append(("user", console_input))
        try:
            reply = agent.handle_console_request(state, console_input)
            st.session_state.console_messages.append(("agent", reply))
        except Exception as exc:
            st.session_state.console_messages.append(("agent", f"Tool execution failed: {exc}"))

for role, message in st.session_state.console_messages[-8:]:
    st.markdown(f"**{role.title()}:** {message}")

show_tool_logs(state)
show_results(state)
