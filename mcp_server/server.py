"""Local MCP server exposing reconciliation tools over stdio."""

from __future__ import annotations

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from mcp_server import tools as tool_impl

app = Server("business-reconciliation-consultant")


@app.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="inspect_transaction_file",
            description="Inspect a local CSV file and return structural metadata.",
            inputSchema={
                "type": "object",
                "required": ["file_path"],
                "properties": {"file_path": {"type": "string"}},
            },
        ),
        types.Tool(
            name="suggest_mapping",
            description="Suggest canonical reconciliation field mappings using deterministic heuristics.",
            inputSchema={
                "type": "object",
                "required": ["internal_schema", "partner_schema"],
                "properties": {
                    "internal_schema": {"type": "object"},
                    "partner_schema": {"type": "object"},
                },
            },
        ),
        types.Tool(
            name="run_reconciliation",
            description="Run deterministic reconciliation and save a result CSV.",
            inputSchema={
                "type": "object",
                "required": ["internal_file_path", "partner_file_path", "mapping"],
                "properties": {
                    "internal_file_path": {"type": "string"},
                    "partner_file_path": {"type": "string"},
                    "mapping": {"type": "object"},
                    "status_mapping": {"type": "object"},
                },
            },
        ),
        types.Tool(
            name="analyze_mismatches",
            description="Group reconciliation mismatches and summarize likely causes.",
            inputSchema={
                "type": "object",
                "required": ["result_file_path"],
                "properties": {"result_file_path": {"type": "string"}},
            },
        ),
        types.Tool(
            name="explain_case",
            description="Explain one reconciled transaction using row-level facts only.",
            inputSchema={
                "type": "object",
                "required": ["result_file_path", "transaction_id"],
                "properties": {
                    "result_file_path": {"type": "string"},
                    "transaction_id": {"type": "string"},
                },
            },
        ),
        types.Tool(
            name="generate_action_plan",
            description="Generate a short deterministic business action plan from reconciliation outputs.",
            inputSchema={
                "type": "object",
                "required": ["metrics", "mismatch_analysis"],
                "properties": {
                    "metrics": {"type": "object"},
                    "mismatch_analysis": {"type": "object"},
                },
            },
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> dict:
    if name == "inspect_transaction_file":
        return tool_impl.inspect_transaction_file(arguments["file_path"])
    if name == "suggest_mapping":
        return tool_impl.suggest_mapping(arguments["internal_schema"], arguments["partner_schema"])
    if name == "run_reconciliation":
        return tool_impl.run_reconciliation(
            arguments["internal_file_path"],
            arguments["partner_file_path"],
            arguments["mapping"],
            arguments.get("status_mapping"),
        )
    if name == "analyze_mismatches":
        return tool_impl.analyze_mismatches(arguments["result_file_path"])
    if name == "explain_case":
        return tool_impl.explain_case(arguments["result_file_path"], arguments["transaction_id"])
    if name == "generate_action_plan":
        return tool_impl.generate_action_plan(arguments["metrics"], arguments["mismatch_analysis"])
    raise ValueError(f"Unknown tool: {name}")


async def _run() -> None:
    async with stdio_server() as streams:
        await app.run(streams[0], streams[1], app.create_initialization_options())


def main() -> None:
    # stdio keeps tool execution local and avoids exposing a network service.
    anyio.run(_run)


if __name__ == "__main__":
    main()
