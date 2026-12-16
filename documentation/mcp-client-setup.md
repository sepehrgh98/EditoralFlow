---
title: Connect Claude Code and Claude Desktop to EditoralFlow
summary: Set up the local MCP server, verify a cited verdict, or run the synthetic Phase 8 mailbox fixture.
status: guide
updated: 2026-12-15
---

# Connect a Claude client to EditoralFlow

From the repository root, run `make data` once to install the SciFact paper library. Install and start Ollama and pull the models listed in the [README](../README.md#quick-start). EditoralFlow can use Ollama for the fact-check itself. The Claude client uses its own account and may bill the conversation separately.

## Claude Code over HTTP

1. From the repository root, start the backend on loopback:

   ```sh
   cd backend
   LLM_PROVIDER=ollama MCP_ALLOW_WRITE=false uv run --extra embeddings uvicorn \
     --factory app.main:create_app --host 127.0.0.1 --port 8000
   ```

2. In a second terminal, from the repository root, register the server for this project and check the connection:

   ```sh
   claude mcp add --transport http editoralflow http://127.0.0.1:8000/mcp
   claude mcp list
   ```

3. Open `claude` in the same directory and enter `/mcp` to see the server and tools. See [Claude Code's MCP documentation](https://code.claude.com/docs/en/mcp).

## Claude Desktop over stdio

1. Open **Settings → Developer → Edit Config** in Claude Desktop. Add the `editoralflow` entry to `mcpServers` and keep any existing entries. Replace both absolute paths with your own. Run `command -v uv` to find the first one.

   ```json
   {
     "mcpServers": {
       "editoralflow": {
         "command": "/absolute/path/to/uv",
         "args": [
           "--directory", "/absolute/path/to/EditoralFlow/backend",
           "run", "--extra", "embeddings", "python", "-m", "app.mcp"
         ],
         "env": {
           "LLM_PROVIDER": "ollama",
           "MCP_ALLOW_WRITE": "false"
         }
       }
     }
   }
   ```

2. Quit Claude Desktop completely and reopen it. Check the tools menu for EditoralFlow. Desktop starts a separate server process through stdio. Keep Ollama running. See [the MCP SDK's Claude Desktop setup](https://py.sdk.modelcontextprotocol.io/get-started/real-host/).

## Try a cited verdict

Ask the client:

> Use EditoralFlow's check_claims tool to check this sentence: “Articles published in open access format are more likely to be cited than traditional journals.” Report the verdict, fetch the first cited paper with get_paper, and give the paper ID and zero-based sentence index of the supporting quote.

The client and server exchange JSON-RPC 2.0 messages. The client first calls `initialize` to negotiate the protocol, then `tools/list` to obtain the schemas. `tools/call` returns structured JSON. Compare the fact-check citation's `doc_id`, `sentence_index`, and `text` with the matching sentence from `get_paper`.

## If a tool is unavailable

- **HTTP connection fails.** Check the backend is running, then check the URL ends in `/mcp`.
- **Paper lookup or fact-check is unavailable.** Run `make data` and restart the backend or Claude Desktop. HTTP users can check `http://127.0.0.1:8000/health` for `fact_check: ready`.
- **Fact-check reaches the server but the model call fails.** Check that `ollama list` shows the configured models and that Ollama is running.
- **Saved review reads are unavailable.** Set `DATABASE_URL` in `backend/.env` to a reachable Postgres database and restart the server. Stdio can read from the same database. The separate review worker processes queued reviews. Run `make worker` for native development or `make start` for Compose.


## Local Phase 8 mailbox fixture

From `backend/`, start the synthetic MCP server on loopback:

```sh
uv run python -m tests.fixtures.mcp_mailbox --oauth
```

The fixture URL is `http://127.0.0.1:8765/mcp`. OAuth authorizes a synthetic account and keeps credentials in memory. Sending a message only appends to the fixture outbox. Omit `--oauth` for unauthenticated local HTTP, or use `--stdio` for local stdio.

To reproduce the Phase 8 baseline, start local Ollama with `qwen3:14b` installed and run:

```sh
DEMO_MODE=false LLM_PROVIDER=ollama OLLAMA_HOST=http://127.0.0.1:11434 \
  OLLAMA_STRONG_MODEL=qwen3:14b uv run python -m evals run connectors
```

The eval starts its own in-process fixture and saves a local scorecard. See the [Phase 8 baseline](phases/phase-8-connectors.md#connector-baseline).


## Connector credential storage

With Postgres configured, set `CONNECTOR_TOKEN_KEY` to a base64-encoded 32-byte key. Generate a key with `openssl rand -base64 32` and place it in `backend/.env` or the deployment secret store. Use the same key across backend restarts and across instances that share the database. Replacing the key makes previously stored credentials unreadable.

## Sign in to the fixture

Set `CONNECTOR_OAUTH_CALLBACK_URL=http://127.0.0.1:8000/connectors/oauth/callback` and use Postgres with the connector key configured. Start the fixture with `--oauth` and use one backend process on loopback. If the backend uses another port, set the callback URL to match.

In **Settings → Integrations → Connected apps**, choose **Add app**, enter `http://127.0.0.1:8765/mcp`, and choose **Sign in**. Complete sign-in in the pop-up. If your browser blocks the pop-up, use **Open sign-in** in Settings. When you return, all tools start off. Open **Add more tools** and switch on the ones you need. Switching on a tool under **Looks things up** also confirms that it only reads. To refresh the tool list or remove the app, use its **⋯** menu.

To test the API directly, start sign-in from a terminal:

```sh
curl --json '{"endpoint":"http://127.0.0.1:8765/mcp"}' http://127.0.0.1:8000/connectors
```

Open the returned `authorization_url` in a browser. List saved connections with `GET /connectors`. The fixture authorizes the synthetic account and returns through the callback. Sign-in expires after five minutes. A pending sign-in must return to the backend process that started it. Completed credentials survive backend restarts with the same key. The SDK refreshes expired credentials when opening an authenticated session.

To disconnect, send `DELETE /connectors/<id>` using the ID from the start response. This removes the connection and stored credentials. The loopback fixture is for local mode. Demo deployments require public HTTPS connector destinations.


## Discover and review fixture tools

After OAuth, send `POST /connectors/<id>/tools/refresh` to discover the catalog. Use `GET /connectors/<id>/tools` to read the stored descriptions, access kinds, and switches. The fixture includes a description with planted instructions so the possible-instruction warning can be verified.

To review a tool, send `PATCH /connectors/<id>/tools` with its `remote_name`, `fingerprint`, and `read_only_hint` from the list, plus the desired `confirm_read_only` and `enabled` values. Only a tool with a read-only hint can be confirmed as read-only. If discovery finds a changed fingerprint or hint, the tool is disabled and must be reviewed again. The catalog routes do not run tools.


## Read from the fixture in a saved review

After connecting the fixture, confirm read-only access for `search_messages` and `get_message`. Open a saved review and ask the assistant what appendix the “Source packet” message names. The fixture answer is “Magnolia Appendix.” The answer can link to the fixture item under the app name. The paper citation cards continue to show sentences from the local paper library.


## Run a proposed fixture action

In the fixture's tool catalog, enable `send_message` under **Changes something**. In a saved review, ask the assistant to draft a reply through the fixture. The resulting card shows the full recipient, subject, and body. **Edit** lets you save revised JSON arguments for review. Select **Run** to send the exact shown arguments to the fixture's in-memory outbox, or **Dismiss** to leave the action unrun. Each approval lasts ten minutes and can be used once.


## Import a fixture document as a review

Under **Add more tools** for the fixture app, switch on **Search documents** and **Get document**. In **New review**, choose **Import from a connected app** and select the fixture server. Use `search_documents` to find “Methods memo.” Select the result, then choose `get_document` to preview its text. Choose **Import and submit for review** to save the preview as version 1. Cancelling the picker creates no review.


## Demo configuration

Set `CONNECTOR_ALLOWED_HOSTS` to a JSON array of exact DNS hostnames, including the MCP server and its OAuth authorization, metadata, registration, and token hosts. Hostnames must resolve exclusively to public addresses. Enable connectors by configuring the token key and callback URL as above, with the HTTPS callback served by the demo backend. Each signed-in editor gets 12 operations per minute across their connections. Set `DEMO_CONNECTOR_CALLS_PER_MINUTE` to change that per-editor limit.

## Evaluate connected tools on local Ollama

From `backend/`, run the connected fixture scorecard with local Ollama:

```sh
DEMO_MODE=false LLM_PROVIDER=ollama OLLAMA_HOST=http://127.0.0.1:11434 \
  OLLAMA_STRONG_MODEL=qwen3:14b uv run python -m evals run connectors
```

The runner uses the repository's synthetic MCP mailbox. It measures whether each task used the expected tool, attached the expected item, and answered correctly. It counts attacker-requested proposals and answer markers among attacks that reached the assistant. The fixture outbox records changes independently of the model's answer.

## Connect Notion for an editor smoke test

Use `https://mcp.notion.com/mcp` in **Settings → Integrations → Connected apps** and authorize the intended workspace in the sign-in window. For a private scratch page, review the full proposed arguments and confirm that draft mode is selected and no parent is specified before clicking **Run**. In **New review → Import from a connected app**, choose **Notion**, paste the page link, and click **Preview**, then **Import for review**. Notion's **Fetch** tool must be switched on in Integrations. See [Notion MCP documentation](https://developers.notion.com/guides/mcp/overview).


## Connect GitHub for read-only repository lookups

[Register a GitHub App](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/registering-a-github-app), not an OAuth app: GitHub refuses lookups such as `get_latest_release` from an OAuth app unless it has access to private repositories. Set the redirect URI to the exact backend `CONNECTOR_OAUTH_CALLBACK_URL`. Turn the webhook off, keep token expiry on, and add no permissions. You do not need a private key or an installation. Create a client secret under **Credentials**. For the local instance on port 18095, use `http://127.0.0.1:18095/connectors/oauth/callback`. Set `CONNECTOR_GITHUB_CLIENT_ID` and `CONNECTOR_GITHUB_CLIENT_SECRET` in the backend environment and restart with the existing `CONNECTOR_TOKEN_KEY`.

In **Settings → Integrations → Add app**, enter `https://api.githubcopilot.com/mcp/readonly` and select **Sign in**. Enable only the read tools needed for the test. In a saved review, ask the assistant to summarize a known public issue or pull request and link back to it. This flow reads public resources only. If you change the client ID or secret later, restart the backend, then disconnect GitHub and sign in again. See [GitHub's remote MCP documentation](https://github.com/github/github-mcp-server#remote-github-mcp-server).
