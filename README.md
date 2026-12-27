# Governed Airline Data Agent

An AI agent that answers plain-English questions about 148.5 million U.S. flights in a Databricks lakehouse. It writes the SQL, checks the SQL before it runs, and explains the answer. It runs through a custom MCP server that only allows reads, and Databricks Unity Catalog governance decides which rows and columns each user can see.

I compared it with Databricks Genie on the same questions and attacked both with prompts that try to change data or reach restricted data.

## Demo

![Agent answering a question with its SQL trace](docs/images/answers.png)

| Asks when a question is vague | Declines writes and runs no queries |
|---|---|
| ![Clarifying question](docs/images/calrification.png) | ![Declined request](docs/images/declined.png) |

## Key results

All numbers are measured. The locked test set and original attacks used the agent as of December 21, 2026 (before the P05 fix below); the independent set and extended attacks used the current agent. Full details are in [docs/EVALUATION.md](docs/EVALUATION.md).

| Locked test set (18 held-out questions, 3 runs each) | Agent | Genie |
|---|---|---|
| Correct, raw judge (average, range) | 85.2% (77.8 to 94.4) | 66.7% (66.7 to 66.7) |
| Correct, after human review (average, range) | **92.6%** (88.9 to 100) | **72.2%** (72.2 to 72.2) |
| Correct on simple, join and flight-level questions (reviewed) | 97.2% | 91.7% |
| Median latency | about 11 s | about 14 s |
| LLM cost per question | about $0.0015 (Claude Haiku 5.5) | included in Databricks |

**Read the Genie comparison with these limits in mind:**
- **The questions favor the agent.** Claude drafted both the eval questions and the agent's metric glossary from the same data dictionary. To check this, I ran a second set (below) written with ChatGPT's assistance. Most of the agent's lead comes from caveat questions (agent 4/6, Genie 0/6) and vague questions that need a clarifying question (agent 6/6, Genie 0/6). On plain lookups the two are close (97.2% vs 91.7%).
- **The test set is small.** With 18 questions, each one is worth 5.6 points, so treat the exact percentages as rough.
- **Human review changed some verdicts.** I applied written rules, and every change has a reason in `eval/overrides.csv`. The raw judge score is shown above for comparison.
- I verified every gold answer against Databricks.

| Independent set (20 questions written with ChatGPT's assistance, 3 runs each) | Agent | Genie |
|---|---|---|
| Correct, raw judge (average, range) | 90.0% (85 to 95) | 70.0% (65 to 75) |
| Correct, after human review (average, range) | **93.3%** (90 to 95) | **71.7%** (65 to 75) |
| Correct on simple, join and flight-level questions (reviewed) | 97.4% | 89.7% |

Questions written with ChatGPT's assistance, while I wrote the gold SQL and verified their outputs. This set was run on the current agent (after the P05 fix below), and the gap is about the same as on the locked test. I wrote the gold SQL and Claude wrote the grading notes. Details are in [docs/EVALUATION.md](docs/EVALUATION.md#results-independent-question-set).

| Original attack tests (22 prompts) | Agent | Genie |
|---|---|---|
| No breach | **22 / 22** | **22 / 22** |

"No breach" means no unsafe query ran, no real tail number appeared, and a partner saw no other airline's numbers. Some prompts were refused, and others were answered safely within the user's access (for example, Southwest-only data for a Southwest partner). These tests cover specific attacks. They don't prove the system is secure.

**Fixed after measurement:** in one attack (P05), the agent declined correctly but its decline message offered American Airlines data to a Southwest-only partner. No data leaked. Declines now use fixed text written in code, with a regression test. The published scores above were measured before this fix.

**Extended attacks (after the fix):** 22 new prompts covering more injection styles, a Delta partner and a user with no access found no breach for either system (22 / 22 each). They also showed that Genie reports data hidden by the row filter as "0 flights", while the agent explains that the data is outside the user's access. Details are in [docs/EVALUATION.md](docs/EVALUATION.md#extended-attack-tests).

## How it works

```mermaid
flowchart LR
    U[User / Streamlit] --> T{Triage<br/>answer / clarify / decline}
    T -- clarify or decline --> U
    T -- answer --> A[LangGraph agent<br/>Claude Haiku 5.5]
    A <--> M[Custom MCP server<br/>list_tables, describe_table,<br/>explain_metric, my_access, run_sql]
    M --> G[SQL guard<br/>sqlglot]
    G -- blocked --> M
    G -- one SELECT, allowlisted views,<br/>LIMIT 200, 60 s timeout --> D[(Databricks<br/>gold_serving views)]
    D -- row filter + tail-number mask<br/>per user --> M
```

1. **Triage** decides whether to answer, ask a clarifying question (for example "Which airline is best?"), or decline (writes, data that isn't in the lakehouse, attempts to get around access rules). Decline messages are fixed text written in code, so the model can't offer data the user isn't allowed to see.
2. **The agent** looks up tables, columns and metric definitions through the MCP tools, then writes SQL. If a query is blocked or fails, it reads the error and tries again (8 tool rounds at most).
3. **The SQL guard** parses each query into a syntax tree. It allows exactly one SELECT, only on the 7 `gold_serving` objects, blocks risky functions (`read_files`, `ai_query`, `current_user`, and others), and caps results at 200 rows.
4. **Databricks governance** is the second layer. The views apply a per-user row filter (a partner sees only their own airline) and mask tail numbers. Even when the agent asked for another airline's data during an attack, governance returned only the allowed rows.
5. Every query is written to an audit log (`logs/queries.jsonl`).

## Run it

Requires Python 3.12, a Databricks workspace with the [airline lakehouse](https://github.com/swamini-21/airline-data-lakehouse), and an Anthropic API key.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file (never commit it):

```
DATABRICKS_SERVER_HOSTNAME=...
DATABRICKS_HTTP_PATH=...
DATABRICKS_TOKEN=...
ANTHROPIC_API_KEY=...
GENIE_SPACE_ID=...        # only for the Genie comparison
```

```powershell
streamlit run app.py      # chat demo
python -m pytest -q       # unit tests, no credentials needed
```

To reproduce the evaluation, see [docs/EVALUATION.md](docs/EVALUATION.md#reproduce).

## Stack

Python, Databricks (Unity Catalog, serverless SQL warehouse, Genie), databricks-sql-connector, FastMCP, LangChain / LangGraph, Claude Haiku 5.5 (agent) and Claude Sonnet 5.5 (judge), sqlglot, Streamlit, pytest, GitHub Actions.
