# Phase 5 investigation brief

## Run offline

Install the brief dependencies in the project environment:

```sh
source .venv/bin/activate
python -m pip install -r requirements-brief.txt
python -m pytest -q tests/test_brief.py
```

Use a database with Phases 1–3 registered and an ISO Monday. The command uses the exact preceding Monday. The original workbook has no approved demo week, so use the same unavailable comparison as the Phase 4 reconciliation sample for a workbook run:

```sh
python -m retail_desk.brief --db outputs/desk.duckdb --week 2009-12-07 \
  --mode fixture --out outputs/brief-limited
```

Use the capacity-ready Phase 4 test database for the eligible, auditable demo path:

```sh
python -m retail_desk.brief --db outputs/powerbi-import-fixture/fixture.duckdb \
  --week 2020-01-27 --mode fixture --out outputs/brief-fixture
```

The second command uses the Monday from the fixture's Phase 3 selection record. Fixture mode describes the offline adapter. The first command reads original-workbook evidence. The second reads synthetic verification evidence, including its watchlist invoice. Treat those runs as distinct.

## Live mode

Use [brief.env.example](../brief.env.example) for the provider and model defaults. Make an authorized OpenAI API credential available as `OPENAI_API_KEY` in the process environment and select a model with JSON output support. The live request sends the allowlisted packet to the configured provider. Verify that sharing the invoice and stock keys in the packet is authorized before starting a live run.

```sh
python -m retail_desk.brief --db outputs/desk.duckdb --week 2009-12-07 \
  --mode live --provider openai --model "$RETAIL_BRIEF_MODEL" --timeout 30 \
  --out outputs/brief-live
```

The adapter uses the OpenAI Responses API with JSON object output and `store: false`. Local JSON Schema and claim validation are authoritative. Transport uses a request socket timeout and caps the returned body size. The CLI can also resolve provider and model from `RETAIL_BRIEF_PROVIDER` and `RETAIL_BRIEF_MODEL`. The key is read from the environment, transmitted in the authorization header, and excluded from logs and artifacts. The provider response body is excluded from error messages. Successful live metadata records the provider, model, and UTC run date. Live runs may vary in optional citations. [OpenAI Responses structured output guide](https://developers.openai.com/api/docs/guides/structured-outputs)

On a failed live run, the CLI exits nonzero and writes a failed `run_status.json` with an error code. Missing credentials, provider/timeout errors, malformed JSON, schema errors, and unsupported citations have distinct error codes. The command clears the previous managed output files in that folder at the start of the run, stages replacements, and publishes status last. A folder has a usable brief only when its current status is `complete` or `limited` and the packet IDs match. Unrelated files are preserved. Use separate output folders to keep previous runs. Live mode never falls back to the offline adapter.

## Evidence policy and schema

The prewritten `sql/brief_*.sql` queries bind the requested Monday and open DuckDB read-only. The allowed views are `weekly_bridge`, `product_contributions`, `country_contributions`, `cancellation_baseline`, and `invoice_watchlist`. The provider has no tools or SQL execution path. The packet excludes customer IDs, raw workbook rows and locations, and arbitrary descriptions. Treat stock codes, countries, and invoice keys as dataset values. The renderer escapes dataset labels for Markdown.

- The weekly bridge retains audited observed levels and the exact prior Monday. Formal changes are available only when `comparison_eligible` is true. Missing or ineligible weeks get explicit gap codes. An unavailable comparison carries no formal changes or contribution ranks.
- Product and country evidence includes at most the first three decreases and three increases each. DuckDB ranks use the documented stable key tie-break, with the Unknown flag as part of the dimension key. Watchlist evidence includes up to the first three original watchlist records ordered by per-week rank then invoice key.
- Money is encoded as signed integer strings at 10¹⁸ units per GBP. Counts also use integer strings in typed claims. GBP prose displays pennies, with exact values in the JSON. Net percent change follows `weekly_bridge.net_change_pct` and is rounded in SQL to whole basis points using `round(net_change_pct * 100)`. Baseline fraction fields are rounded using `round(rate * 10000)`. DuckDB rounds halfway values away from zero. The brief presents basis points divided by 100 as percentages.
- Each evidence record has a stable reference, approved view, row keys and underlying field. The packet ID is the SHA-256 of its canonical JSON excluding the ID itself. The versioned [evidence schema](../schemas/brief_evidence.v1.json) and [response schema](../schemas/brief_response.v1.json) reject extra fields. The response carries no free prose.
- Validation binds each citation to its exact claim kind, unit, integer value, and direction. Contribution citations also bind dimension, Unknown flag and rank. Invoice citations bind the selected-week watchlist reference, invoice key, displayed invoice ID, net and rank. The response must include all available scalar metrics, rank-one negative contributions in each dimension when present, at least one invoice when present, and every packet omission exactly once. Factual prose comes from templates applied to validated claims. The rate screen is descriptive and watchlist entries are review leads.

## Artifacts and verification

| Artifact | Contents |
| --- | --- |
| `evidence.json` | Versioned packet, exact units, missing codes, and view/key provenance |
| `response.json` | Schema- and evidence-validated structured response |
| `brief.md` | Rendered, cited briefing and provenance |
| `run_status.json` | Completion, limitation, or failure marker for the current run |

The fixture demo's `weekly_bridge.delta_net` for 2020-01-27 is `-111234568790123464` scale-18 units. The packet and response carry that same integer under `weekly_bridge/2020-01-27/delta_net`. The Markdown displays **−£0.11** with the reference. Fixture `invoice_watchlist.invoice_net` for week 2020-01-27 and invoice key `000031` is `24691357802469134` units. The packet, response, and brief use the displayed ID and drill-through key `000031`, with rank 1 and `invoice_watchlist/2020-01-27/000031` as the reference. Its historical cancellation baseline is unassessed at seven target invoices.

The original-workbook limited brief uses the exact prior Monday 2009-11-30. It shows audited levels and the coverage reasons, with formal changes, contributions, and invoice examples unavailable. Neither workflow makes a provider call in fixture mode. Live transport and failure paths were exercised with mocks and a credentials-missing invocation. No credentialed live request was sent.

Phase 6 can consume the schemas and the four published artifacts. Check the run status, schema version, packet ID, and week before presenting results. Resolve citations through each evidence record's approved view and row key.
