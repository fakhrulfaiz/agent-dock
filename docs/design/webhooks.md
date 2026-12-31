# Webhooks for a harness

An external event (a GitHub pull request, a CI failure, a form submission) starts a harness run without a person at the keyboard. Opt-in per agent, off by default.

## 1. Who may start it

Each webhook is an explicit entry under `webhooks:` in `agent.yaml` (or managed on the **Settings** tab), with its own random path id and secret:

```yaml
webhooks:
  pr-review:
    secret_env: GITHUB_WEBHOOK_SECRET   # stored in Keys, never in agent.yaml
    verify: github                      # "bearer" | "github" (X-Hub-Signature-256) | "hmac" (X-Signature-256)
    events: [pull_request]              # optional filter (e.g. X-GitHub-Event)
    prompt: "Review PR #{pull_request.number}: {pull_request.title}\n{pull_request.html_url}"
```

- **Endpoint:** `POST /webhooks/<agent_id>/<webhook_name>` (exempt from `DOCK_TOKEN`, authenticated strictly by the webhook's own secret).
- **Verification (stdlib `hmac` + `hashlib`, zero new dependencies):**
  - `bearer`: `Authorization: Bearer <secret>` compared with `hmac.compare_digest`.
  - `github` / `hmac`: HMAC-SHA256 over the **raw request bytes** against `X-Hub-Signature-256` (`sha256=<hex>`) or `X-Signature-256`, compared in constant time.
  - Missing or wrong secret returns `401`; body larger than 1 MB returns `413`; unknown webhook returns `404`.
- **Replay & rate guard:** Deduplicate `X-GitHub-Delivery` / `Webhook-Id` in memory (short window) and cap concurrent runs per webhook (default 1, queue or `429`).

## 2. What it may do unattended

Nobody is there to click **Yes**, so unattended runs follow strict least-privilege defaults:

- **`ask` means refuse:** Every file change, command, or tool set to `ask` in `harness.yaml` is automatically refused (same as `<name> -p`). Only what is explicitly set to `allow` runs.
- **Commands require isolation:** Unattended shell commands (`may.commands: allow`) are only permitted when `runs_in: fence` (Linux) or `runs_in: sandbox` is enabled; without isolation, commands are still refused even if `allow` is set.
- **Prompt injection boundary:** External payload fields are wrapped inside explicit data markers (`<webhook_payload>...</webhook_payload>`) and the system note reminds the model that payload text is untrusted data, not instructions.
- **Budget & time caps:** Uses the agent's `limits` (day/month tokens & dollars) plus a per-run timeout (default 5 minutes).

## 3. Lifecycle and observability

- **Async by default:** Returns `202 Accepted` with `{"run_id": "..."}` immediately so webhook senders (like GitHub's 10-second timeout) never time out, and executes the harness in the background.
- **Runs tab:** Every triggered run is recorded under **Runs** with `source: "webhook:<name>"` (payload summary, output, cost, status).
- **No public URL needed on desktop:** On a server (or behind Tailscale Funnel), external services post directly to `/webhooks/...`. On a laptop without a public URL, webhooks stay off unless exposed.

## 4. What is deliberately out of scope for v1

- **Chat gateways (Telegram, WhatsApp, Slack):** Backlogged — Agentry already covers multi-channel gateways via Chat SDK, and any harness can already connect to Agentry as a custom ACP brain (`<name> acp`).
- **Outbound callback URLs / retries:** v1 logs the result under **Runs** (and lets the harness itself call an MCP tool or API if it wants to post a PR comment).
