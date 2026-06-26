# Business Reconciliation Consultant Agent

## Problem statement

Finance and operations teams often reconcile internal transaction exports against partner payment files manually. That slows issue resolution and makes it harder to explain discrepancies quickly.

## Why agents are useful

This project demonstrates an agent that does not perform all logic inside the model. Instead, it reasons about the operator request, explicitly calls MCP tools, observes deterministic results, and returns business-friendly advice.

## Architecture

`Streamlit UI -> Consultant Agent -> MCP Client -> MCP Server -> Pandas tools over local CSV files`

The agent uses a local stdio MCP server so tool usage is explicit and inspectable in the demo.
If the local MCP stdio runtime is unavailable in a given environment, the app falls back to an in-memory MCP session so tool execution still goes through the MCP server.

## MCP tool list

1. `inspect_transaction_file(file_path)`
2. `suggest_mapping(internal_schema, partner_schema)`
3. `run_reconciliation(internal_file_path, partner_file_path, mapping)`
4. `analyze_mismatches(result_file_path)`
5. `explain_case(result_file_path, transaction_id)`
6. `generate_action_plan(metrics, mismatch_analysis)`

## Course concepts demonstrated

- Agent system behavior
- Explicit tool use through MCP
- Deterministic business logic with Pandas
- Safe fallback behavior when no LLM key is configured
- Business-facing recommendation generation

## Setup instructions

1. Create a virtual environment if desired.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Optionally copy `.env.example` to `.env` and add an `OPENAI_API_KEY`.
4. Run the app:

```bash
streamlit run app.py
```

## Demo flow

1. Load the sample CSV files or upload your own.
2. Inspect both files.
3. Ask the agent to suggest a mapping.
4. Accept or adjust the mapping.
5. Ask the agent to run reconciliation.
6. Review tool call logs, metrics, and the result table.
7. Ask the agent to explain a transaction or recommend next steps.

## Security notes

- API keys are never hardcoded and are loaded from environment variables only.
- The app validates file type and enforces a file size limit.
- Uploaded CSVs are parsed locally and never executed as code.
- Malformed CSV parsing errors are caught and shown safely.
- Tool logs avoid printing full sensitive data rows.
- Comments in the code explain security-sensitive choices such as stdio MCP usage and local file validation.

## Limitations

- The reconciliation logic focuses on one canonical transaction ID match path.
- Status normalization is heuristic and intentionally minimal.
- The LLM is optional and only polishes language; it does not replace deterministic reconciliation logic.
- The app uses local files only and does not persist runs beyond generated output CSVs.

## Future improvements

- Add richer status normalization dictionaries by partner.
- Add date-window matching for late-arriving partner records.
- Add optional chart summaries in the UI.
- Add automated tests for tool outputs and agent flows.

## Deployment notes

### Streamlit Community Cloud

- Add the required dependencies from `requirements.txt`.
- Configure `OPENAI_API_KEY` as a Streamlit secret if LLM phrasing is desired.
- Ensure the app starts with `streamlit run app.py`.

### Hugging Face Spaces

- Use a Streamlit Space.
- Add environment variables in the Space settings.
- Keep file uploads within the local storage limits for the Space.
