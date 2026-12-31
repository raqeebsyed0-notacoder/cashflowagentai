# Qafloor finance and judge-path fixes

Date: 2026-12-31
Branch: qafloor-prod-2026-12-29 (local, not pushed)
Scope: the six findings from the 29 Dec research in docs/research/finance-product.md and docs/research/security-auth.md.

## Verification status

- Task verify command: 52 passed, 477 deselected.
- Key files (finance correctness, login throttle, MCP server, analysis): 44 passed.
- Full suite: 528 passed, 2 skipped, 0 failed, including the nested audit run.
- No test was skipped, mocked or narrowed to make a number pass.

## 1. Mixed currencies are never summed

Finding: cash_position summed cash, receivables and payables across records regardless of currency, so an AED cash balance and a USD receivable became one number.

Patch:
- src/cashflow/analysis/dataset.py: CURRENCY_EXPONENTS, DEFAULT_CURRENCY_EXPONENT, currency_exponent, quantize_money, record_currency, dataset_currencies and require_single_currency.
- src/cashflow/analysis/cash_position.py: currency_totals groups by currency, cash_position calls require_single_currency, quantizes every total with the currency exponent and returns the resolved currency.
- src/cashflow/analysis/forecast.py: forecast_basis and scenario_forecast call require_single_currency, so a mixed-currency forecast is refused before any number is produced.

Behaviour: an AED cash balance with a USD receivable raises ValueError("mixed currencies refused: AED, USD") from cash_position, forecast_basis and scenario_forecast. currency_totals returns separate AED and USD totals and no blended total. No exchange rate is invented.

Tests: tests/test_finance_correctness.py - test_currency_totals_group_mixed_currencies_instead_of_summing, test_cash_position_refuses_mixed_currencies.

## 2. Three-decimal currencies keep the third decimal

Finding: all money was quantized to 0.01, so KWD, BHD and OMR lost their third decimal.

Patch: dataset.py maps KWD, BHD and OMR to exponent 3 and every other currency to 2; quantize_money uses Decimal(1).scaleb(-exponent). cash_position and forecast quantize with the dataset currency instead of a flat 0.01.

Test: test_three_decimal_currency_keeps_third_decimal uses KWD cash 1000.001 and receivable 500.002. Opening is 1000.001, inflow is 125.001 (500.002 * 0.5 / 2 rounded half-up at 3 decimals), closing is 1525.002, all with exponent -3. The same 1.234 is 1.234 in KWD and 1.23 in AED.

## 3. VAT is a parameterised field, not a hidden addition

Finding: there was no VAT line and no rate parameter.

Patch:
- forecast.py: forecast_basis accepts vat_rate (default 5), validates 0-100, and scenario_forecast adds vat_on_revenue and vat_inclusive_revenue to every ForecastMonth. net_cash_flow stays net; VAT is a pass-through, so it is shown, not added to cash.
- analysis/vat.py: vat_breakdown and vat_breakdown_inclusive with the same rate parameter and currency minor units.
- mcp_server.py prepare_pack: the pack figures carry invoice_vat_rate, invoice_net_fils, invoice_vat_fils and invoice_gross_fils, and the assumptions carry a note that the invoice is shown VAT-inclusive at the default 5 percent UAE rate.

Decision and default: the founder has not ruled the VAT law. The default is 5 percent UAE, used as a display breakdown only. The invoice total is treated as VAT-inclusive so the cash figure stays 96,000: net 91,428.57, VAT 4,571.43, gross 96,000.00. This is not a tax determination.

Tests: test_vat_is_a_parameterised_display_field_not_a_cash_change (SAR sample: revenue 300,000.00, VAT 15,000.00, inclusive 315,000.00, net cash flow 170,000.00 unchanged, expected closing 911,050.00 unchanged; rate 0 gives zero VAT), test_vat_breakdown_net_and_inclusive (15 percent, inclusive extraction, invalid rates), test_vat_keeps_three_decimals_in_kwd, test_pack_figures_carry_vat_breakdown (9,142,857 + 457,143 = 9,600,000).

## 4. No non-interactive approval bypass

Finding: director_approve.py --yes wrote the approval state the portal reads without a typed confirmation.

Patch: director_approve.py no longer accepts --yes. The CLI requires an interactive typed confirmation (the pack id or yes). Empty input prints "Aborted: confirmation not given. Nothing approved." and exits non-zero without writing. The approval record stores confirmed True plus the approver, the approver email and the content hash.

Tests: tests/test_mcp_server.py - test_director_approve_has_no_non_interactive_bypass asserts --yes is rejected as an unknown argument and writes nothing, empty input aborts with nothing written, and a typed yes writes confirmed True. The existing send-once and approval tests feed a typed confirmation through a helper instead of --yes.

## 5. Login throttle is per account and per IP

Finding: the throttle keyed on the client IP, so behind one shared proxy one account's failures locked every account, including a demo table of judges.

Patch: app.py keeps a per-account bucket (10 failures per 300 seconds) and a separate per-IP bucket (50 failures per 300 seconds). An account failure records that account and its IP; a success clears the account but not the IP. The IP budget is much higher so one account cannot lock a shared proxy or the other accounts behind it.

Tests: tests/test_login_throttle.py - test_login_throttle_is_per_account_not_per_shared_ip (10 failures for one account, then a different account and the director still sign in from the same IP), test_login_throttle_ip_budget_is_separate_from_account (60 failures across distinct accounts fill the IP budget and then block an untouched account from that IP, while the hammered account is blocked by its own account bucket), test_login_throttle_does_not_leak_between_director_and_tenant.

## 6. Opening balance reconciliation warning

Finding: the opening balance was never reconciled with the imported ledger, so an unexplained opening propagated silently.

Patch: analysis/reconciliation.py (new) defines reconcile and a one-line warning when opening plus movements do not equal closing. forecast.py calls reconcile for each scenario and puts the warning in ScenarioForecast.warnings when the result is unbalanced; a balanced forecast has no warnings.

Tests: test_reconciliation_warns_when_opening_plus_movements_do_not_match (difference -50 and the exact one-line warning), test_forecast_reconciliation_is_silent_when_it_ties (forecast warnings empty and the closing ties), test_forecast_warns_when_reconciliation_is_unbalanced (a monkeypatched unbalanced result produces a warning containing "does not match").

## Files changed

- src/cashflow/analysis/dataset.py, cash_position.py, forecast.py, reconciliation.py (new), vat.py (new), __init__.py
- src/cashflow/director_approve.py
- src/cashflow/mcp_server.py
- src/cashflow/web/app.py
- tests/test_finance_correctness.py (new), tests/test_login_throttle.py (new), tests/test_mcp_server.py
- fleet/outbox/forecasting.json (the forecasting claim now carries the VAT fields and empty warnings so the verification gate recomputes it cleanly)

## Not changed

- Founder Traefik configuration and euphoria-vision.com were not touched.
- Nothing was pushed. No credentials, webhook secrets or live payment data were added.
- No price was set. The VAT rate is a parameter with a default and a note, as the brief allows.

## Reproduce

cd /home/euphoria/euphoria-v2/work/qf-prod
test -s docs/FINANCE-FIXES-2026-12-31.md
env -u PYTHONPATH PYTHONPATH=src .venv/bin/python -m pytest tests -q -k "currency or vat or approval or throttle or rounding"