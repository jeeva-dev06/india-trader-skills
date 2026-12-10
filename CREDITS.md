# Credits

india-trader-skills is a new, unified codebase. It reuses architecture, rules and, where noted,
adapted code from the MIT-licensed projects below. Each is used under the MIT License; the
copyright notices are reproduced as that license requires.

| project | what this repo takes from it | how |
| --- | --- | --- |
| [Jakeschincariol/trader-skill](https://github.com/Jakeschincariol/trader-skill) | JSON handoff pipeline (targets -> orders), budget/cash-buffer sizing, the hard risk gate (PASS/BLOCK, fingerprinted verdicts, batch-as-if-filled), the broker's three-gate rule and verbatim-yes check | design re-implemented for NSE/INR |
| [Jakeschincariol/day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) | trade-plan schema, scanner -> entry -> exit flow, the time-machine replay idea | design re-implemented with Indian costs, gap fills and a seeded Monte Carlo |
| [Indian trading skills pack, by Shubham Kumar](https://github.com/Shubhamkumartrichy) | 2026 statutory rates (STT after the 1 Apr 2026 F&O hike, NSE charges after 1 Mar 2026), Groww schedule and DP charge, 2026 holiday list, expiry-shift rule, broker MCP endpoints, tax rules | rates cross-checked against NSE circulars; `inr()` and the charges calculation structure in `shared/charges_calc.py` are adapted from its `charges.py` |
| [Bhala-Srinivash/nse-trading-skills](https://github.com/Bhala-Srinivash/nse-trading-skills) | multi-timeframe confluence (weekly -> daily -> intraday), RSI divergence, Fibonacci, ATR/Chandelier trailing stops, Groww MCP prompt flow | rules re-implemented as deterministic scripts |
| [LogeshR15/screener-mcp](https://github.com/LogeshR15/screener-mcp) | the fundamental/filings data layer the screener, analyst, smart-money and news skills consume | optional MCP server, not vendored |
| [zerodha/kite-mcp-server](https://github.com/zerodha/kite-mcp-server) | the secondary-broker reference (tool names, hosted vs self-hosted capabilities) | capability map in `shared/brokers/capabilities.py` |

Official references used for facts (not code): NSE circulars FATAX73524 (STT), NSE/FA/73061
(transaction charges), FAOP71777 (2026 holidays); Groww pricing and Trade API / Python SDK
documentation (`growwapi`, MIT); Groww's static-IP guide; SEBI's retail algo framework.

## Copyright notices

- Copyright (c) 2026 Jake Schincariol (trader-skill, day-trader-skill), MIT License.
- Copyright (c) 2026 Shubham Kumar (Indian trading skills pack), MIT License.
- Copyright (c) 2026 Bhala Srinivash (nse-trading-skills), MIT License.
- Copyright (c) 2026 Logesh Ramasamy (screener-mcp), MIT License.
- Copyright (c) 2025 Zerodha Tech (kite-mcp-server), MIT License.

The full MIT License text is in [LICENSE](LICENSE).
