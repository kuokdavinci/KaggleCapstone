# Architecture

```text
Streamlit UI
  -> Consultant Agent
    -> MCP Client (stdio)
      -> MCP Server
        -> Pandas tools over local CSV files
```

## Flow

1. The user uploads or loads two local CSV files.
2. The consultant agent decides which MCP tool to call next.
3. The MCP server executes deterministic Pandas logic.
4. The UI shows tool call history, metrics, mismatch analysis, and a business report.

## Security notes

- Files are validated as CSV before processing.
- Uploaded content is stored locally for the current app session only.
- Tool logs show summaries rather than full raw data.
- API keys are loaded from environment variables only.
