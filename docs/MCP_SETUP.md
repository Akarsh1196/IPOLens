# Connect IPOLens to Claude Desktop or Claude Code (MCP)

**MCP** (Model Context Protocol) is a standard way to give an AI app a menu of tools. IPOLens runs a small local MCP server. Claude Desktop starts it, reads the tool descriptions, and can then call the tools when you ask about IPOs.

All seven tools are **read-only and offline**. None can run shell commands, read arbitrary files or reach the internet. Even with `ENABLE_GMP_FETCH=true`, the MCP server never fetches GMP or IPO details: it returns what the web app last stored, with dates and the source, so Claude can say how fresh it is. Open the company's IPO & GMP page in the web app to refresh it.

## 1. Prepare

```bash
make setup
make demo
```

`make demo` loads the FAKE demo data so there is something to ask about. For real use, upload filings in the web app first (`make run`).

## 2. Print your exact config snippet

```bash
make mcp-config
```

It prints the Claude Desktop JSON and the Claude Code command, with the correct absolute paths for your machine. The JSON looks like this (your paths will differ):

```json
{
  "mcpServers": {
    "ipolens": {
      "command": "/ABSOLUTE/PATH/TO/IPOLens/.venv/bin/python",
      "args": ["-m", "app.mcp_server.server"]
    }
  }
}
```

There is **no `env` block and no API key**. The server loads the `.env` file from the project folder by itself, so your key never has to be written into Claude Desktop's config.

## 3. Add it to Claude Desktop

1. Open Claude Desktop, then **Settings**, then **Developer**, then **Edit Config**. This opens `claude_desktop_config.json`.
   - macOS path: `~/Library/Application Support/Claude/claude_desktop_config.json`
   - Windows path: `%APPDATA%\Claude\claude_desktop_config.json`
2. Paste the `ipolens` block inside `"mcpServers"` (keep any servers you already have).
3. Save, then **fully quit and reopen** Claude Desktop.
4. Click the tools/connectors icon in a new chat. You should see **ipolens** with 7 tools.

### Claude Code instead

Run the command `make mcp-config` printed, once:

```bash
claude mcp add --scope user ipolens -- /ABSOLUTE/PATH/TO/IPOLens/.venv/bin/python -m app.mcp_server.server
```

Then `claude mcp list` should show `ipolens: ... ✓ Connected`.

## 4. The tools

| Tool | Use it for |
|---|---|
| `list_companies` | which companies and filings are loaded (get `company_id` here first) |
| `search_filing` | questions answered from the filing pages, with page citations. Leave `company_id` empty to search every filing (cross-company questions) |
| `get_financials` | stored numbers: value, unit, source page, auto/verified. A value is stored only when the filing confirms it, so some years can be missing |
| `get_ipo_details` | price band, lot size, dates, issue size |
| `get_gmp` | latest GMP, implied listing price, with the unofficial warning |
| `compare_companies` | 2 to 4 companies side by side, including computed ratios |
| `gmp_backtest_summary` | how accurate GMP has been across stored IPOs |

There is also a prompt template, **`ipo_analysis_checklist`**, a step-by-step way to review one IPO with the tools. Find it in the prompt/attachment menu.

## 5. Five example prompts

1. "Which companies do you have filings for?"
2. "What was DemoTech's revenue and PAT for FY2024, and are those numbers verified?"
3. "What are the main risk factors in the DemoTech DRHP? Cite pages."
4. "Compare DemoTech and Trojan Labs on revenue and P/E at the upper band."
5. "What is the latest GMP for DemoTech and how reliable has GMP been historically?"

Claude should answer from tool results, show page numbers, say when numbers are `auto` (unverified) and repeat that GMP is unofficial. If you ask "Should I subscribe?" it should decline to advise.

### What to expect

- The **first** `search_filing` call takes about 20 seconds while the embedding and reranker models load. Later calls take 1 to 6 seconds.
- `search_filing` gives the same answers the evals measured: hybrid search, reranker and top_k 8. See `docs/EVAL_RESULTS.md`.
- Amounts are never converted between lakh, crore and million by the LLM. `compare_companies` converts them in code.

## 6. Test without Claude Desktop

Run the server in a terminal with the official inspector (needs Node.js once):

```bash
npx @modelcontextprotocol/inspector .venv/bin/python -m app.mcp_server.server
```

Or run the built-in tests, which call all seven tools through the MCP layer and check that the server never makes a web fetch:

```bash
.venv/bin/python -m pytest tests/test_mcp.py -q
```

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| No "ipolens" in Claude Desktop | Check the JSON is valid, the path points to `.venv/bin/python`, and you fully quit and reopened Claude Desktop. |
| Server disconnects at once | Run the command from the snippet by hand in a terminal to see the error. Run `make setup` first. |
| `list_companies` is empty | Run `make demo` or upload a filing. The MCP server and the web app share the same database in `data/`. |
| `search_filing` returns an LLM error | LIVE mode needs a valid key in `.env`. Use `LLM_PROVIDER=mock` to test without one. |
| Logs | Claude Desktop writes MCP logs under `~/Library/Logs/Claude/` (macOS). The server logs to stderr only. |

## 8. Security notes

- The server speaks over **stdio** to the app that starts it. It opens no network port.
- Inputs are validated (enums for metrics, a pattern for fiscal years, number ranges). Bad input is rejected before any code runs.
- Text inside PDFs is **data**. Retrieved passages are scrubbed of instruction-like sentences and passed to the model as untrusted data, and the safety eval includes a PDF with hidden instructions.
