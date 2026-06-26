"""Consultant agent that drives MCP tool calls."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, UTC
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session
from openai import OpenAI

from agent.prompts import FALLBACK_GUIDANCE, SYSTEM_PROMPT
from mcp_server.server import app as mcp_app


def _extract_structured_content(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        return structured
    content = getattr(result, "content", None) or []
    if content:
        first = content[0]
        text = getattr(first, "text", "")
        if text:
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"text": text}
    return {}


@dataclass
class ToolLogEntry:
    timestamp: str
    tool_name: str
    input_summary: dict[str, Any]
    output_summary: dict[str, Any]
    success: bool


@dataclass
class AgentState:
    internal_file_path: str | None = None
    partner_file_path: str | None = None
    internal_schema: dict[str, Any] | None = None
    partner_schema: dict[str, Any] | None = None
    mapping: dict[str, Any] | None = None
    status_mapping: dict[str, str] = field(default_factory=dict)
    reconciliation_result: dict[str, Any] | None = None
    mismatch_analysis: dict[str, Any] | None = None
    action_plan: dict[str, Any] | None = None
    tool_logs: list[ToolLogEntry] = field(default_factory=list)


class ConsultantAgent:
    def __init__(self) -> None:
        self.api_key = os.getenv("OPENAI_API_KEY")
        self.base_url = os.getenv("OPENAI_BASE_URL") or None
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url) if self.api_key else None
        self.mcp_transport_available = True

    async def _call_tool_async(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        server_params = StdioServerParameters(
            # Reuse the current interpreter so the MCP server sees the same installed packages.
            command=sys.executable,
            args=["-m", "mcp_server.server"],
            env={**os.environ},
        )
        async with stdio_client(server_params) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await asyncio.wait_for(session.initialize(), timeout=1.5)
                result = await asyncio.wait_for(session.call_tool(tool_name, arguments), timeout=5)
                return _extract_structured_content(result)

    async def _call_tool_inmemory_async(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        async with create_connected_server_and_client_session(mcp_app, raise_exceptions=True) as session:
            result = await asyncio.wait_for(session.call_tool(tool_name, arguments), timeout=10)
            return _extract_structured_content(result)

    def call_tool(self, state: AgentState, tool_name: str, arguments: dict[str, Any]) -> Any:
        if not self.mcp_transport_available:
            result = asyncio.run(self._call_tool_inmemory_async(tool_name, arguments))
            summary = self._summarize_output(result)
            summary["transport"] = "mcp-inmemory"
            summary["fallback_reason"] = "MCP stdio transport previously failed in this session."
            state.tool_logs.append(
                ToolLogEntry(
                    timestamp=datetime.now(UTC).isoformat(),
                    tool_name=tool_name,
                    input_summary=self._sanitize_input(arguments),
                    output_summary=summary,
                    success=True,
                )
            )
            return result
        try:
            result = asyncio.run(self._call_tool_async(tool_name, arguments))
            summary = self._summarize_output(result)
            summary["transport"] = "mcp-stdio"
            state.tool_logs.append(
                ToolLogEntry(
                    timestamp=datetime.now(UTC).isoformat(),
                    tool_name=tool_name,
                    input_summary=self._sanitize_input(arguments),
                    output_summary=summary,
                    success=True,
                )
            )
            return result
        except Exception as exc:
            self.mcp_transport_available = False
            try:
                result = asyncio.run(self._call_tool_inmemory_async(tool_name, arguments))
                summary = self._summarize_output(result)
                summary["transport"] = "mcp-inmemory"
                summary["fallback_reason"] = str(exc)
                state.tool_logs.append(
                    ToolLogEntry(
                        timestamp=datetime.now(UTC).isoformat(),
                        tool_name=tool_name,
                        input_summary=self._sanitize_input(arguments),
                        output_summary=summary,
                        success=True,
                    )
                )
                return result
            except Exception:
                pass
            state.tool_logs.append(
                ToolLogEntry(
                    timestamp=datetime.now(UTC).isoformat(),
                    tool_name=tool_name,
                    input_summary=self._sanitize_input(arguments),
                    output_summary={"error": str(exc)},
                    success=False,
                )
            )
            raise

    def _sanitize_input(self, arguments: dict[str, Any]) -> dict[str, Any]:
        sanitized = dict(arguments)
        if "internal_schema" in sanitized:
            sanitized["internal_schema"] = {"columns": sanitized["internal_schema"].get("columns", [])}
        if "partner_schema" in sanitized:
            sanitized["partner_schema"] = {"columns": sanitized["partner_schema"].get("columns", [])}
        return sanitized

    def _summarize_output(self, result: Any) -> dict[str, Any]:
        if isinstance(result, dict):
            summary = {}
            for key in ("row_count", "columns", "unresolved_fields", "metrics", "issue_counts", "result_file_path", "priority_summary", "transaction_id", "reconciliation_status"):
                if key in result:
                    summary[key] = result[key]
            if not summary:
                summary["keys"] = list(result.keys())[:8]
            return summary
        return {"result_type": type(result).__name__}

    def inspect_files(self, state: AgentState) -> str:
        if not state.internal_file_path or not state.partner_file_path:
            return "Both internal and partner CSV files are required before inspection."

        state.internal_schema = self.call_tool(state, "inspect_transaction_file", {"file_path": state.internal_file_path})
        state.partner_schema = self.call_tool(state, "inspect_transaction_file", {"file_path": state.partner_file_path})
        return "I inspected both files and captured their schema metadata."

    def suggest_mapping(self, state: AgentState) -> str:
        if not state.internal_schema or not state.partner_schema:
            return "I need inspection results for both files before suggesting a mapping."

        result = self.call_tool(
            state,
            "suggest_mapping",
            {
                "internal_schema": state.internal_schema,
                "partner_schema": state.partner_schema,
            },
        )
        state.mapping = result["field_mapping"]
        state.status_mapping = result.get("status_mapping", {})
        unresolved = result.get("unresolved_fields", [])
        if unresolved:
            return f"I suggested a mapping, but these fields need review: {', '.join(unresolved)}."
        return "I suggested a mapping for the required reconciliation fields."

    def run_reconciliation(self, state: AgentState) -> str:
        if not state.internal_file_path or not state.partner_file_path:
            return "Both files must be available before reconciliation can run."
        if not state.mapping:
            return "A confirmed mapping is required before reconciliation can run."

        state.reconciliation_result = self.call_tool(
            state,
            "run_reconciliation",
            {
                "internal_file_path": state.internal_file_path,
                "partner_file_path": state.partner_file_path,
                "mapping": state.mapping,
                "status_mapping": state.status_mapping,
            },
        )
        return "I ran the reconciliation and saved a result CSV."

    def analyze_next_steps(self, state: AgentState) -> str:
        if not state.reconciliation_result:
            return "Reconciliation must run before I can recommend next steps."

        result_file_path = state.reconciliation_result["result_file_path"]
        state.mismatch_analysis = self.call_tool(
            state,
            "analyze_mismatches",
            {"result_file_path": result_file_path},
        )
        state.action_plan = self.call_tool(
            state,
            "generate_action_plan",
            {
                "metrics": state.reconciliation_result["metrics"],
                "mismatch_analysis": state.mismatch_analysis,
            },
        )
        return self._render_action_plan(state.action_plan)

    def explain_transaction(self, state: AgentState, transaction_id: str) -> str:
        if not state.reconciliation_result:
            return "Reconciliation must run before I can explain a transaction."
        explanation = self.call_tool(
            state,
            "explain_case",
            {
                "result_file_path": state.reconciliation_result["result_file_path"],
                "transaction_id": transaction_id,
            },
        )
        facts = explanation.get("facts", [])
        status = ", ".join(explanation.get("reconciliation_status", []))
        return f"Transaction {transaction_id} has status {status}. {explanation.get('explanation', '')}".strip() + (
            f" Facts used: {len(facts)} row(s)." if facts else ""
        )

    def handle_console_request(self, state: AgentState, message: str) -> str:
        lowered = message.lower().strip()
        if "inspect" in lowered:
            return self.inspect_files(state)
        if "suggest" in lowered and "mapping" in lowered:
            return self.suggest_mapping(state)
        if "run reconciliation" in lowered or "reconcile" in lowered:
            return self.run_reconciliation(state)
        if "explain transaction" in lowered or lowered.startswith("explain "):
            transaction_id = message.split()[-1]
            return self.explain_transaction(state, transaction_id)
        if "what should i do next" in lowered or "next" in lowered or "action plan" in lowered:
            return self.analyze_next_steps(state)
        return self._fallback_response(message)

    def _render_action_plan(self, action_plan: dict[str, Any]) -> str:
        lines = []
        if action_plan.get("priority_summary"):
            lines.append("Priority issues: " + ", ".join(action_plan["priority_summary"]))
        if action_plan.get("recommended_actions"):
            lines.append("Recommended actions: " + " ".join(action_plan["recommended_actions"]))
        if self.client:
            return self._polish_with_llm("\n".join(lines))
        return "\n".join(lines)

    def _fallback_response(self, message: str) -> str:
        lowered = message.lower()
        if "inspect" in lowered:
            return FALLBACK_GUIDANCE["inspect"]
        if "mapping" in lowered:
            return FALLBACK_GUIDANCE["mapping"]
        if "reconcile" in lowered:
            return FALLBACK_GUIDANCE["reconciliation"]
        if "explain" in lowered:
            return FALLBACK_GUIDANCE["explain"]
        if "next" in lowered:
            return FALLBACK_GUIDANCE["next"]
        return "I can inspect files, suggest mapping, run reconciliation, explain a transaction, or recommend next steps."

    def _polish_with_llm(self, content: str) -> str:
        if not self.client:
            return content
        try:
            response = self.client.responses.create(
                model=self.model,
                input=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": f"Rewrite this as a short business-facing update without adding facts:\n{content}"},
                ],
            )
            return getattr(response, "output_text", content) or content
        except Exception:
            return content
