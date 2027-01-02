# vaquill-mcp

<!-- mcp-name: io.github.Vaquill-AI/vaquill-mcp -->

Vaquill AI US Law: the MCP server for [Vaquill](https://www.vaquill.ai), a legal data lab for AI. Covers US federal and 50-state statutes and regulations (USC, CFR, state codes and administrative codes, constitutions, court rules, agency guidance), then case law, session laws, rulemaking, bills, local law and legislative history. Search, resolve citations, browse the hierarchy, and ground answers in official sources, all from your AI tools.

Vaquill also publishes hosted MCP servers for Indian law and for Indian regulatory publications. See [Three hosted servers](#three-hosted-servers).

[![Discord](https://img.shields.io/badge/Discord-Join%20the%20community-5865F2?logo=discord&logoColor=white)](https://discord.gg/GQtnwxf8nQ)

## Quick Start

### Prerequisites

Sign up at [app.vaquill.ai/auth/signup](https://app.vaquill.ai/auth/signup) to get your API key (new accounts get 2,000 free API credits, no card required). Steps for AI agents: [vaquill.ai/agents](https://www.vaquill.ai/agents).

### Three hosted servers

Vaquill hosts four separate MCP servers. Each one is its own connector, so add
only the ones you need and add each one on its own. You sign in once per
server. The same API key and the same credit balance work on all four.

| Server | Covers | URL |
|--------|--------|-----|
| Vaquill AI US Law | US federal and state statutes, regulations and case law | `https://mcp.vaquill.ai/mcp` |
| India law | Central and State Acts, judgments, tribunal records | `https://in-mcp.vaquill.ai/mcp` |
| India regulatory | Circulars, notifications and orders from SEBI, RBI and other regulators | `https://reg-mcp.vaquill.ai/mcp` |
| Gulf (GCC) legislation | Legislation and tax law of the UAE, Saudi Arabia, Qatar, Oman, Bahrain and Kuwait, in Arabic and English | `https://gcc-mcp.vaquill.ai/mcp` |

Each accepts sign-in with a Vaquill account, or a bearer key sent as
`Authorization: Bearer vq_key_...`. Each also has a `/s/vq_key_...` form with the
key in the path, which is deprecated. The steps below use the US URL: swap in
the host you want.

To run India law locally instead, see `--jurisdiction IN` under Claude
Desktop. Regulatory publications are hosted only. Gulf legislation runs locally
with `--jurisdiction GCC`.

### Claude.ai (Web)

No installation needed. Add as a remote MCP server from **Customize > Connectors > Add custom connector**:

**Option A: Bearer token (recommended)**

Open the **Request headers** section of the same dialog and add the credential there:

```
URL:            https://mcp.vaquill.ai/mcp
Header name:    Authorization
Header value:   Bearer vq_key_your_key_here
```

Claude sends the value exactly as you type it and adds no scheme of its own, so the value
field holds `Bearer vq_key_...` and **not** `Authorization: Bearer vq_key_...`.

**Option B: API key in the URL (compatibility)**

```
https://mcp.vaquill.ai/s/vq_key_your_key_here
```

Still live, and still the only form that works where a client cannot send a
header at all. Prefer Option A everywhere else: a credential in a URL is
recorded in server logs, proxies and browsing history, which is why Anthropic's
connector guidance advises against it and the MCP specification prohibits it.

Available on Claude Pro, Max, Team, and Enterprise plans. The Request headers section is in
beta and is enabled per account, it accepts a short allowlist of header names, and it holds at
most four. On Team and Enterprise an owner adds the connector under Organization settings first.

### Claude Desktop

Open the config file from **Settings > Developer > Edit Config**:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- Linux: `~/.config/Claude/claude_desktop_config.json`

```json
{
  "mcpServers": {
    "vaquill": {
      "command": "uvx",
      "args": ["vaquill-mcp"],
      "env": {
        "VAQUILL_API_KEY": "vq_key_your_key_here"
      }
    }
  }
}
```

For **Indian law**, add `--jurisdiction IN`. One process serves one
corpus, so run two entries if you want both. There is no local mode for Indian
regulatory publications: use the hosted server for those.

```json
{
  "mcpServers": {
    "vaquill": {
      "command": "uvx",
      "args": ["vaquill-mcp"],
      "env": { "VAQUILL_API_KEY": "vq_key_your_key_here" }
    },
    "vaquill-india": {
      "command": "uvx",
      "args": ["vaquill-mcp", "--jurisdiction", "IN"],
      "env": { "VAQUILL_API_KEY": "vq_key_your_key_here" }
    }
  }
}
```

Quit Claude completely and reopen it. It does not reload the file.

### Claude Code

**Remote (no install):**

```bash
claude mcp add --transport http --scope user vaquill \
  https://mcp.vaquill.ai/mcp \
  --header "Authorization: Bearer vq_key_your_key_here"
```

**Local (via uvx):**

```bash
claude mcp add --scope user vaquill -e VAQUILL_API_KEY=vq_key_your_key_here \
  -- uvx vaquill-mcp
```

`--scope user` registers the server for every project; the default is the current directory
only. `-e` stores the key with the registration, so it survives Claude Code being launched
from an IDE, which an `export` in your shell profile does not. Both `--header` and `-e` are
variadic, so they have to come after the server name.

### Cursor

Edit `~/.cursor/mcp.json` for every project, or `.cursor/mcp.json` for one.

**Remote:**

```json
{
  "mcpServers": {
    "vaquill": {
      "url": "https://mcp.vaquill.ai/mcp",
      "headers": {
        "Authorization": "Bearer vq_key_your_key_here"
      }
    }
  }
}
```

**Local (via uvx):**

```json
{
  "mcpServers": {
    "vaquill": {
      "command": "uvx",
      "args": ["vaquill-mcp"],
      "env": {
        "VAQUILL_API_KEY": "vq_key_your_key_here"
      }
    }
  }
}
```

### VS Code (Copilot)

Add to `.vscode/mcp.json`. For every project instead of one, run the
**MCP: Open User Configuration** command and use the same shape there.

**Remote:**

```json
{
  "inputs": [
    {
      "type": "promptString",
      "id": "vaquill-authorization",
      "description": "Authorization header value",
      "password": true
    }
  ],
  "servers": {
    "vaquill": {
      "type": "http",
      "url": "https://mcp.vaquill.ai/mcp",
      "headers": {
        "Authorization": "${input:vaquill-authorization}"
      }
    }
  }
}
```

The credential goes in a prompt rather than in the file, so the file is safe to commit. VS Code
asks for it on first start and remembers it. Restart the server after saving, or the tools will
not appear.

**Local (via uvx):**

```json
{
  "servers": {
    "vaquill": {
      "type": "stdio",
      "command": "uvx",
      "args": ["vaquill-mcp"],
      "env": {
        "VAQUILL_API_KEY": "vq_key_your_key_here"
      }
    }
  }
}
```

### Windsurf

Add to `~/.codeium/windsurf/mcp_config.json`.

**Remote:**

```json
{
  "mcpServers": {
    "vaquill": {
      "serverUrl": "https://mcp.vaquill.ai/mcp",
      "headers": {
        "Authorization": "Bearer vq_key_your_key_here"
      }
    }
  }
}
```

Windsurf uses `serverUrl` for a remote server, not `url`, and interpolates `${env:VAR}` if you
would rather read the credential from the environment.

**Local (via uvx):**

```json
{
  "mcpServers": {
    "vaquill": {
      "command": "uvx",
      "args": ["vaquill-mcp"],
      "env": {
        "VAQUILL_API_KEY": "vq_key_your_key_here"
      }
    }
  }
}
```

## Available Tools

The US server, **Vaquill AI US Law**, publishes 35 tools, the hosted India server 40 and the
regulatory server 7, counting `search` and `fetch`. Every one is read-only.
22 US tools are generated from an allow-list of routes in the live OpenAPI document
(`US_TOOL_ROUTES` in `server.py`); a route the API adds is not a tool until it is listed there.
The other 11 are hand-written in `us_tools.py` because each merges several routes.
Each description ends with the credit cost, read at startup from the live pricing table.
Law change alerts (boards and watches) are deliberately **not** MCP tools: create and manage
them in the Vaquill console or over the REST API.

### Statutes and regulations

| Tool | Description |
|------|-------------|
| `search_us_statutes` | Search statutes, regulations, constitutions, court rules and agency guidance. Ranked by meaning, or `matchType: "boolean"` for terms and connectors, paged to the end. |
| `count_statute_sections` | Exact section count for a scope, or for a Boolean expression. |
| `list_statute_divisions` | Walk a code's hierarchy one level at a time. |
| `get_us_statute_section` | Metadata for one or up to 50 sections by `actId`. |
| `get_us_statute_section_text` | The text of a section, with tables and images where printed. |
| `get_section_dossier` | Everything about one section in one call: text, definitions, changes, citing sections and cases, rulemaking, enactments, register notices. |
| `get_section_cross_state` | The same provision in other states, ranked by similarity. |
| `get_section_changes` | What our refreshes observed changing on a section. |
| `resolve_citations` | Statute, regulation and case citations, resolved together in one call. |
| `extract_citations` | Find and resolve every statute and regulation citation in a passage of text. |
| `list_law_sources` | What the server holds, per corpus and jurisdiction (free). |

### Case law

| Tool | Description |
|------|-------------|
| `search_us_cases` | Full-text search over opinions, one result per case. A `query` is required. |
| `get_us_case` | One or up to 50 decisions by `caseId`. |
| `get_us_opinion` | The text of one or more opinions, as `text` or `html`. |
| `get_case_citations` | The cases a decision or one opinion cites, or that cite it. |
| `get_case_parentheticals` | How later decisions describe a case. |
| `get_case_statutes` | The statutes and regulations a case cites. |
| `list_us_courts` | Courts, their `courtId` and what we hold per court (free). |
| `get_us_oral_argument` | One oral argument record, or a list by court, docket and date. |

### Session laws, rulemaking, bills, local law, legislative history

| Tool | Description |
|------|-------------|
| `list_session_laws` / `search_session_laws` | State session laws (acts as enacted): list by session and date, or keyword search of the enacted text. |
| `get_session_law` / `get_session_law_body` | One or more session laws by id, and the printed text. |
| `search_federal_rulemaking` | Federal dockets, everything on one CFR part, or court rules committee records. |
| `search_state_registers` | State administrative register notices. |
| `get_rulemaking_record` | Open any rulemaking record; the id's form picks it (docket, RIN, CFR section, committee record, register item). |
| `search_us_bills` / `get_us_bills` | Federal and state bills: search, then read records, actions, votes, versions, text and diffs. |
| `search_local_law` / `get_local_law_sections` | Municipal and county codes, charters and zoning ordinances. |
| `search_legislative_history` / `get_legislative_history_document` | Hearings, committee reports, floor debate, CRS reports and state bill analyses. |

### Account and the generic pair

| Tool | Description |
|------|-------------|
| `get_credit_usage` | Free. Balance, next expiry, the price of each tool and spend over the last `days` days. |
| `search` | Generic one-string corpus search returning `{id, title, url}`. |
| `fetch` | Generic one-string retrieval returning `{id, title, text, url, metadata}`. |

`search` and `fetch` exist because ChatGPT's deep research and company-knowledge
connectors match a corpus server by those exact names and their single-string
signature. Any client that can call the typed tools should prefer them.
`fetch` accepts an act_id, a citation URL, a bare path, or a citation such as `42 U.S.C. 1983`.

### Resources and prompts

This server is not only tools. An MCP server generated from an OpenAPI document
publishes one tool per endpoint and nothing else; these two primitives are where
the knowledge that is not in the API lives, and neither costs anything in the
per-turn tool budget.

**Resources** (read, don't call):

| Resource | Contents |
|----------|----------|
| `vaquill://guide` | How to use the corpus correctly: identifier rules, what "still good law" actually means here, what an empty change list does and does not tell you, and where the cost is. Not backed by any endpoint. |
| `vaquill://us/coverage` | Coverage matrix: every corpusType and its per-jurisdiction counts. Free. |
| `vaquill://in/filters` | The filter vocabulary the India corpus actually holds. Free. |
| `vaquill://pricing` | Live credit pricing. Free. |

**Prompts** (workflows, with the traps built in):

| Prompt | What it encodes |
|--------|-----------------|
| `good_law_check(citation)` | `actStatus` vs `goodLawStatus` vs `amendmentHistory`, and why `unknown` means no currency verdict is asserted, which is different from out of date. |
| `fifty_state_survey(topic, states)` | Check coverage first, so "no such law" and "not in our corpus" are never conflated. |
| `whats_changed(since, corpus, state)` | Change capture is observation, not effect; an empty result is not "nothing was amended". |
| `cite_check(text)` | Batch-resolve rather than looping, then verify the passage's claims against each section. |
| `old_code_citation(citation)` | India: map IPC/CrPC to the BNS/BNSS provision in force since 1 July 2024 before answering. |
| `indian_provision_check(question)` | India: read the filter vocabulary first, and state the amendment caveat correctly. |

### Indian law

A **separate server on its own host**, not a path on `mcp.vaquill.ai`. It serves
three corpora: Central and State Acts (with the instruments of the principal
regulators: SEBI, RBI, MCA, IRDAI, TRAI, DGFT), Supreme Court and High Court
judgments, and tribunal records. The Acts corpus holds 22,265 enactments and
1,098,577 individually addressable sections.

```
https://in-mcp.vaquill.ai/mcp             sign in with your Vaquill account, or Authorization: Bearer vq_key_your_key_here
https://in-mcp.vaquill.ai/s/vq_key_your_key_here      key in the path, deprecated
```

Same API key, same credit balance as the other servers. Sign in once for this
server: signing in to the US server does not cover it.

Circulars, orders, notices and press releases are **not** here. They are on the
regulatory server below. Translation is REST only, not MCP.

| Tool | Description |
|------|-------------|
| `search_acts` | Search Indian legislation down to the section. |
| `list_acts` | Browse and filter enactments by jurisdiction, regulator, year, status. |
| `india_act_record` | One act's record: standing, source links (text, PDF, HTML) and counts. |
| `get_act_section_body` | The publisher's full text for one provision. |
| `get_act_amendments` | Amendment history: what changed, by which Act, effective when. |
| `resolve_india_citation` | The provision named by a citation, such as `s.302 IPC`. |
| `get_corresponding_provisions` | Map a repealed criminal code to its 2023 replacement (IPC to BNS, CrPC to BNSS). |
| `search_india_cases` | Search Supreme Court and High Court judgments by meaning and by words. |
| `list_india_courts` | The canonical court registry, with per-court holdings. |
| `get_india_case_body` | A judgment's full text. |
| `resolve_india_case` | A case id, SCR citation or case number to the judgment it names. |
| `list_india_tribunal_forums` | The fifteen tribunal forums, with record counts. Call it first. |
| `search_india_tribunal_matters` | Matters whose title, petitioner or respondent contains your term. |
| `get_india_tribunal_matter` | Everything held about one tribunal matter. |
| `get_pricing_in` / `get_india_credit_balance` | Per-endpoint credit costs and your remaining credits. Free. |
| `search` / `fetch` | The same generic pair described above, over Indian law. |

The tribunal tools search **metadata**, not judgment text: no extracted text
exists in that corpus, so a matter whose title or parties do not contain your
term will not be found.

**Each corpus is its own server, deliberately.** The US, India and regulatory
OpenAPI documents are disjoint, and each app derives its entire tool set from
one of them, so a US connection never exposes an Indian tool and the reverse.
That also keeps an integrator's context window to the corpus they actually work
in. Each server has its own host, so each one supports sign-in as well as an API
key (see "Why a subdomain" below).

> **Older connectors.** India used to be a path on the US host,
> `https://mcp.vaquill.ai/in/mcp` (and `/in/s/{key}`). That address stopped
> working on 26 November 2026. Remove a connector saved against it and add
> `https://in-mcp.vaquill.ai/mcp` instead, which also supports sign-in.

### Indian regulatory publications

Circulars, notifications, orders, notices and press releases from named Indian
regulators (SEBI, RBI and others), captured from the publishers themselves. This
is administrative material rather than binding authority, which is why it is a
separate server from Indian law. A **separate server on its own
origin**, not a path on `mcp.vaquill.ai` or `in-mcp.vaquill.ai`:

```
https://reg-mcp.vaquill.ai/mcp            Authorization: Bearer vq_key_..., or sign in over OAuth
https://reg-mcp.vaquill.ai/s/vq_key_...   key in the path, deprecated, for clients that cannot send a header
```

Hosted only: the package has no local (stdio) mode for regulatory publications,
and `--jurisdiction IN` serves primary law, not this corpus. Add it as its own
connector and sign in once for it. Same API key and credit balance as the other
servers. The key needs the single `reg:read` permission, which covers every tool
and every publisher.

| Tool | Description |
|------|-------------|
| `search_regulatory_documents` | Search by words and filters: publisher, source, lane, document type, publication and first-seen dates. Cursor paged. |
| `get_regulatory_document` | One document by id, with the extracted text (paged), the changed lines of the last diff or every capture on request. |
| `get_regulatory_document_file` | The archived original, returned as a file. |
| `list_regulatory_changes` | What is new, changed or retracted since a time or cursor, in capture order. |
| `get_regulatory_coverage` | What the corpus covers and how fresh each source is: a summary per publisher, or every source on request. |
| `get_india_credit_balance` | Your remaining credits. Free. |
| `get_pricing_in` | Credit-to-price conversion and per-endpoint costs. Free. |

The first five read the corpus. The last two are the same account tools the
India server offers, so you can check your balance and a workflow's price
without switching connections.

Capture began on 2026-08-23. An empty result for an earlier date does not mean
nothing was published. Costs are appended to each description at startup from
the live pricing table.

**Why a subdomain.** OAuth only works at an origin root. Discovery
(RFC 9728) is served from the origin's `/.well-known/*`, and a FastMCP app knows
only its own path, so an app mounted under a prefix advertises the wrong
`resource` URL and serves its document at the wrong location. Claude requires
`resource` to match the URL the user typed, path included. That is why India
primary law and this corpus each have their own host.

#### Running and deploying it

It is the same package and the same `Dockerfile` as `mcp.vaquill.ai`, with a
different entry point. It is deliberately not in `remote_main._MOUNTS`, which
drives the live US connector.

```bash
pip install "vaquill-mcp[remote]"
PORT=8001 vaquill-mcp-regulatory            # or: python -m vaquill_mcp.regulatory_main
curl localhost:8001/health                  # {"status":"ok",...,"corpus":"regulatory"}
```

To deploy, create a second application from this repository and build the
existing `Dockerfile` with one build argument:

```
SERVER=vaquill-mcp-regulatory
```

Leaving it unset builds the `vaquill-mcp-remote` image exactly as before. Point
the new host name at the application and set its own environment (the table
under "Hosted server only" applies unchanged, with these differences):

- `VAQUILL_PUBLIC_URL` is **this** origin, `https://reg-mcp.vaquill.ai`.
- With OAuth on, register `https://reg-mcp.vaquill.ai/auth/callback` as an
  additional redirect URI on the upstream client. Copy the `VAQUILL_OAUTH_*`
  group from the US deployment and change only the public URL and the Redis
  database number, so the deployments do not share OAuth state. The full
  checklist is in the module docstring of `src/vaquill_mcp/origin.py`.
- Without the `VAQUILL_OAUTH_*` group it serves bearer keys only.
- `HOST` and `PORT` behave as above (`0.0.0.0` and `8000`).

At startup it reads the India pricing matrix and logs a warning naming any tool
that has no price row; such a tool is published without a cost line rather than
with a guessed one.

### Gulf (GCC) legislation

One server for the six Gulf Cooperation Council countries, on its own origin.
All six are served in Arabic and English, with Official Gazette data, the
publisher's files and related instruments: general legislation and tax law for the
UAE (federal), Saudi Arabia, Qatar and Oman, and mainly tax law for Bahrain and Kuwait.
Every tool covers the whole region, and the list, search and change tools take an
optional `country` filter (`ae`, `sa`, `qa`, `om`, `bh`, `kw`).

```
https://gcc-mcp.vaquill.ai/mcp            Authorization: Bearer vq_key_..., or sign in over OAuth
https://gcc-mcp.vaquill.ai/s/vq_key_...   key in the path, deprecated, for clients that cannot send a header
```

Same API key and credit balance as the other servers. Sign in once for this
server. For UAE federal legislation the Arabic text is the official text, and the
English text is the publisher's translation. Emirate law (Dubai, DIFC, ADGM) and
court decisions are not on this server yet.

| Tool | Description |
|------|-------------|
| `gcc_resolve_citations` | The instruments and articles named by citations such as `Article 14 of Federal Decree-Law No. 8 of 2017`. |
| `gcc_search` | Search article text with a plain question, by meaning and words, or by exact words, in Arabic or English, filterable by country, type, status, tax topic and year. |
| `gcc_list_instruments` | Browse instruments by country, type, status, tax topic, year or number, newest first. |
| `gcc_get_instrument` | One instrument's record, Gazette data and files, and its outline on request. |
| `gcc_list_provisions` | The articles of one instrument, with their text on request. |
| `gcc_get_provision` | One article in Arabic and English, each text marked official or not, with its history on request. |
| `gcc_list_relations` | Instruments linked to one instrument: amending instruments, executive regulations and decisions issued under it. |
| `gcc_list_changes` | What the publishers changed: instruments added, and texts, statuses, titles and files changed, read with a cursor. |
| `gcc_get_coverage` | What each country holds, its status, and the values every filter accepts. Free. |
| `get_credit_balance` | Your remaining credits. Free. |
| `search` / `fetch` | The same generic pair described above, over Gulf legislation. |

Resources: `vaquill://guide`, `vaquill://gcc/coverage` and `vaquill://pricing`.
Prompt: `gcc_provision_check(question)`.

The server reads one OpenAPI document for the region (`/gcc/openapi.json`) and
appends each tool's cost from the live GCC pricing table at startup.

#### Running and deploying it

The same package and `Dockerfile`, built with `SERVER=vaquill-mcp-origin` and
run with `VAQUILL_ORIGIN=gcc`. Set `VAQUILL_PUBLIC_URL` to
`https://gcc-mcp.vaquill.ai`, and with OAuth on, register
`https://gcc-mcp.vaquill.ai/auth/callback` on the upstream client and give it
its own Redis database number, as for the regulatory server above.

Locally: `vaquill-mcp --jurisdiction GCC`.

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `VAQUILL_API_KEY` | Yes | - | API key (`vq_key_...`) from [vaquill.ai](https://www.vaquill.ai) |
| `VAQUILL_BASE_URL` | No | `https://api.vaquill.ai` | API base URL |
| `VAQUILL_TIMEOUT` | No | `120` | Request timeout in seconds |
| `VAQUILL_JURISDICTION` | No | `US` | **stdio server only.** `US`, `IN` or `GCC`. Selects the OpenAPI document, and therefore the whole tool set. The hosted servers ignore it: US, India primary law, India regulatory and Gulf legislation each run as their own server on their own host. |

### Hosted server only

The variables below apply to `vaquill-mcp-remote` (the deployment behind
`mcp.vaquill.ai`) and are ignored by the stdio server.

OAuth is OFF unless the whole `VAQUILL_OAUTH_*` group is set, and the server
behaves exactly as it did before OAuth existed. A PARTIAL group raises at
startup rather than serving a half-built discovery document, because Claude
caches discovery globally by URL for about five minutes across all users, so a
wrong one outlives the misconfiguration that produced it.

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `HOST` | No | `0.0.0.0` | Listen address |
| `PORT` | No | `8000` | Listen port |
| `VAQUILL_PUBLIC_URL` | With OAuth | - | This server's public URL (`https://mcp.vaquill.ai`). Becomes the OAuth issuer and the `resource` in the protected-resource document, which Claude requires to match the URL the user typed, path included. |
| `VAQUILL_INTERNAL_SECRET` | With OAuth | - | Shared secret for resolving an OAuth user to their `vq_key_`. Must equal `MCP_INTERNAL_SECRET` on the API. Without it an OAuth caller authenticates and then fails at the first tool call. |
| `VAQUILL_OAUTH_UPSTREAM_JWKS_URI` | With OAuth | - | `https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json`. Empty `keys` means the project is still on symmetric HS256 and no token will verify. |
| `VAQUILL_OAUTH_UPSTREAM_ISSUER` | With OAuth | - | `https://<project-ref>.supabase.co/auth/v1` |
| `VAQUILL_OAUTH_AUTHORIZE_URL` | With OAuth | - | `https://<project-ref>.supabase.co/auth/v1/oauth/authorize` |
| `VAQUILL_OAUTH_TOKEN_URL` | With OAuth | - | `https://<project-ref>.supabase.co/auth/v1/oauth/token` |
| `VAQUILL_OAUTH_CLIENT_ID` | With OAuth | - | The STATIC client registered upstream. Dynamic client registration stays off; this server is itself the DCR/CIMD facade. |
| `VAQUILL_OAUTH_CLIENT_SECRET` | With OAuth | - | Secret for that client |
| `VAQUILL_OAUTH_ALGORITHM` | No | `ES256` | Must match the upstream signing key. `RS256` if the project was migrated to RSA. |
| `VAQUILL_OAUTH_AUDIENCE` | No | `authenticated` | Expected `aud` on upstream tokens |
| `VAQUILL_OAUTH_ALLOWED_REDIRECT_URIS` | No | unset (any redirect accepted) | Comma-separated redirect URI patterns a client may register, e.g. `https://claude.ai/api/mcp/auth_callback,http://localhost:*,http://127.0.0.1:*`. Unset keeps today's behaviour so no client changes; set it only after connecting each client by hand. |
| `MCP_ORIGIN_CHECK` | No | `report` | `Origin` check on the MCP endpoint (`/mcp`, `/s/{key}`), never on the OAuth pages. `report` logs `origin_check_foreign` and serves the call, `enforce` answers 403, `off` skips it. A call without `Origin` (every server-side client) is always served; loopback, `vaquill.ai` and the listed clients' web apps are allowed. |
| `MCP_ALLOWED_ORIGINS` | No | - | Extra allowed origins, comma-separated `https://host[:port]`. |

The only redirect URI registered upstream is `https://mcp.vaquill.ai/auth/callback`.
Do NOT also register Claude's (`https://claude.ai/api/mcp/auth_callback`) or Claude
Code's loopback: this server proxies the flow, so the upstream never sees them, and
the ephemeral-port matching RFC 8252 requires is handled here.

## Example Usage

Once configured, you can ask your AI assistant things like:

- "What does 17 CFR 240.10b-5 say about insider trading?"
- "Resolve 42 U.S.C. § 1983 to its section and show the full text"
- "Find California statutes on tenant repair obligations"
- "Browse the Texas statutory codes, then drill into the Penal Code"

## Development

```bash
# Clone and install
git clone https://github.com/Vaquill-AI/vaquill-mcp.git
cd vaquill-mcp
uv sync --all-extras

# Run locally
VAQUILL_API_KEY=vq_key_... uv run vaquill-mcp
```

### Tests

The suite needs no API key and no network access. Every test runs against the
checked-in OpenAPI fixtures in `tests/fixtures/`, and `tests/conftest.py` makes
any unmocked HTTP call raise, so a clone plus `uv sync` is the whole setup.

```bash
uv sync --extra dev --extra remote
uv run pytest                                    # 407 tests
uv run pytest -W error::DeprecationWarning       # what CI runs
```

CI (`.github/workflows/test.yml`) runs two jobs, and they are deliberately not
redundant. `test` runs the suite against the **locked** environment on Python
3.11-3.13. `wheel` builds the package, installs it into a fresh venv **without
the lockfile**, and runs the same suite there. The second reproduces what a
customer gets from `uvx vaquill-mcp`: a lockfile does not constrain anyone
installing the published wheel, so a dependency shipping a breaking major shows
up in that job and nowhere else.

```bash
# Test with FastMCP inspector
uv run fastmcp dev src/vaquill_mcp/server.py
```

## Security

Report a vulnerability to contact@vaquill.ai (see [SECURITY.md](SECURITY.md) and
https://www.vaquill.ai/security/vulnerability-disclosure).

Two things worth knowing before you connect this to an agent that holds other
tools:

- **The server is read-only.** Every tool carries `readOnlyHint: true` and
  `destructiveHint: false`, and none writes, sends or deletes anything. The hints
  describe what the tools can do; they are not a security control, and a client
  should treat annotations from any server as untrusted unless it trusts the server.
- **Returned text is third-party content.** Statutes, notices, agency decisions and
  session laws come from government publishers (and, for some corpora, from vendor
  collection and OCR). We sanitise markup and restrict source links to government
  hosts, but we do not filter wording for instructions, and `openWorldHint: false`
  describes reach, not provenance. The server sends an `instructions` note saying
  so; clients that ignore it should still treat tool output as untrusted.

## How It Works

This package is a thin MCP wrapper around the [Vaquill Developer API](https://www.vaquill.ai/docs/api-reference/). At startup, it fetches the OpenAPI spec from the live API and auto-generates MCP tools using [FastMCP](https://github.com/jlowin/fastmcp). Tool names are derived automatically from each endpoint's OpenAPI operation id, so new API endpoints show up as clean, ready-to-use tools with no package update; key descriptions are refined for optimal LLM performance. The one exception is a short exclusion list in `server.py` (`_ROUTE_MAPS`): the SSE streaming route, and the law change alert routes, which are a product decision rather than a technical limit.

Because the spec is fetched at startup (not bundled), tools automatically reflect any API changes without a package update.

## Credits & Pricing

API calls consume credits. The credit costs in the tables above are current at
the time of writing; the `get_pricing` tool and each tool's own description
always reflect the live price, so treat those as authoritative if they differ.

1 credit = $0.005 USD

## License

MIT

## Community

Questions, ideas, or want to contribute? Join the Vaquill community on [Discord](https://discord.gg/GQtnwxf8nQ).
