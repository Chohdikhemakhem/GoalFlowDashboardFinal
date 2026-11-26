# API Endpoints

All collection endpoints support pagination using `limit` and `offset`.

## Auth

- `POST /api/v1/auth/login`
- `GET /api/v1/auth/me`

## Imports

- `GET /api/v1/imports/batches`
- `POST /api/v1/imports/current-state`
- `POST /api/v1/imports/historical`
- `POST /api/v1/imports/loans` (legacy alias)

Uploads an Excel file containing loan-level data. Required columns:

- `CONTRACT_NO`
- `CLIENT_NO`
- `BRANCH`
- `DAO_NAME`
- `DISBURSEMENT_AMOUNT`
- `PRINCIPAL_OUTSTANDING`
- `TOTAL_PRINCIPAL_DUE_AMT`
- `TOTAL_CUR_NO_OF_DAYS_OVERDUE`
- `TOTAL_DUE_AMT`
- `DISBURSEMENT_DATE`
- `DateEOD`

Historical import requires:

- `period` in `MM/YYYY` or `YYYY-MM`
- optional `replace_existing=true` to replace an already imported month

## Metrics

- `GET /api/v1/metrics/daily?agency_id=&agent_id=&date_from=&date_to=&limit=&offset=`
- `GET /api/v1/metrics/current-credits?agency_id=&agent_id=&date_from=&date_to=&q=&limit=&offset=`
- `GET /api/v1/metrics/summary?agency_id=&agent_id=&date_from=&date_to=`
- `GET /api/v1/metrics/charts?agency_id=&agent_id=&months=&snapshot_batch_ids=`
- `GET /api/v1/metrics/snapshots?agency_id=&agent_id=`
- `GET /api/v1/metrics/portfolio-performance` (portfolio manager dashboard widget)

## Targets

- `GET /api/v1/targets?target_type=&agency_id=&agent_id=&month=&year=&limit=&offset=`
- `POST /api/v1/targets`
- `PUT /api/v1/targets/{target_id}`
- `DELETE /api/v1/targets/{target_id}`

## Bonus

- `GET /api/v1/bonus/rules`
- `POST /api/v1/bonus/rules`
- `POST /api/v1/bonus/calculate`
- `GET /api/v1/bonus/results`

## Users

- `GET /api/v1/users`
- `POST /api/v1/users`

## Complaints

- `GET /api/v1/complaints`
- `POST /api/v1/complaints`
# Planning DAO

Routes ajoutées sous `/api/v1/planning` (authentification requise, accès interdit au rôle `support`) :

- `GET /dates`, `GET /dashboard?snapshot_date=...`
- `GET /items` avec filtres `snapshot_date`, `region`, `agency`, `dao`, `priority`, `par_level`, `status`, `signal`, `search`, `limit`, `offset`, `sort`
- `GET /items/{contract_no}?snapshot_date=...`, `GET /history/{contract_no}`
- `GET /dao`, `GET /dao/{dao_name}`
- `GET /actions`, `POST /actions` (append-only)
- `GET /rules`, `PUT /rules` (super admin uniquement), `GET /rules/tests`
- `POST /generate` (admin et super admin)
- `GET /export.xlsx` (export Excel filtré)

Les périmètres agence, DAO et région viennent du compte connecté et sont imposés par le serveur. Les détails hors périmètre retournent 404.

## Planning DAO additions

- `GET /api/v1/planning/weeks`, `GET /planning/weeks/current?week_start=&priority=&par_level=&signal=&status=&search=&limit=&offset=`: list or read/filter a scoped weekly plan.
- `GET /planning/weeks/current/export.xlsx?week_start=...` exports the selected scoped week. `POST /planning/weeks/generate` (`super_admin`, JSON `{ "week_start": "2026-10-05", "snapshot_date": "2026-10-03", "confirm": true }`) creates it from an explicit snapshot after Monday.
- `GET /planning/calendar?week_start=&agent=` returns working days, cards and the unplaced list. `GET /planning/calendar/team?week_start=` returns scoped team counts and planning/completion rates.
- `GET /planning/dashboard?week_start=...` retains the snapshot response keys and adds the selected week, current aggregate values, frozen priority counts, PAR counts, signal counts, DAO risk totals, and optional base-to-current GLP evolution. It also adds `comparison.reference` (the week's frozen Saturday MCR), `comparison.current` (the latest `CURRENT_STATE` batch, ordered by `imported_at` and then `id`), and scoped `metrics`, `by_dao`, and `by_agency` entries. Each metric contains `reference`, `current`, `delta`, and `delta_pct`; unavailable values or a zero reference produce a `null` percentage rather than a fabricated value. Committee members retain their existing closed-month historical scope. The existing `snapshot_date` mode is unchanged. `priority=P1,P2` and `par_level=PAR30+` are additive weekly-list filters so dashboard counts can be compared with the filtered `total`.
- Weekly-list, item-list, and calendar responses add `current_mcr` metadata; matching contract rows and detail responses add `latest_mcr` and `comparison` where data is available. These are display-only additions; the planning week continues to use its stored Saturday baseline.
- `PUT /planning/calendar/schedule` (`portfolio_manager`, JSON `{ "week_item_id": 12, "expected_scheduled_date": null, "scheduled_date": "2026-10-06" }`) places/moves a card; set `scheduled_date` to `null` to unplace it. A stale state returns 409; invalid dates return 422; out-of-scope items return 404.
- `GET/PUT /planning/alerts/config`, `POST /planning/alerts/evaluate?force=true`: super-admin-only settings and manual evaluation.
- `GET /planning/actions` accepts `week_id`, `from_date`, `to_date`, `dao`, `agency`, `action_type`, and `contract_no` in addition to pagination.

Rules, rule checks, generation runs, manual generation, alert evaluation and alert settings are restricted server-side to `super_admin`.
