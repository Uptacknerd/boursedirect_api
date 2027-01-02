# TODO

## Authentication and session management

- [x] Discover auth API endpoints from `auth.js` bundle
- [x] Implement `BourseDirectClient` with login flow
- [x] Support active 2FA method discovery, TOTP/OTP validation, and final login
- [x] Add interactive CLI prompts for login, password, and required 2FA
- [x] Add session management (verify, list, delete, logout)
- [x] Persist and restore Bourse Direct session cookies using the system keyring

## Async client foundation

- [x] Convert the API client to asynchronous HTTP and add async context management
- [x] Set up project with `src` layout and `pyproject.toml`

## Portfolio and account data

- [x] Implement portfolio listing from account-card HTML (account number, type, holder label, and asset count)
- [x] Add CLI command to list portfolios
- [x] Add aggregate EUR cash support through `get_cash()` using
  `balance.snapshot`/`balance.update` events
- [ ] Add a per-currency cash breakdown endpoint when a stable multi-currency
  source is verified
- [x] Add holdings/positions endpoint (`list_positions` / `stream_positions` in `portfolio.py`)
- [x] Add account-history operation extraction from the authenticated
  `historique-de-compte.php` HTML page (broker-visible window, approximately
  the latest 23 months)
- [x] Add transaction history endpoint (order.snapshot/order.update events over the portfolio WebSocket)
- [ ] Implement `get_portfolio_value()` (contract method; `portfolio_value_history`
  capability currently `False`)
- [ ] Expose `list_accounts()` as required by the `BrokerConnector` protocol (client
  currently offers `list_portfolios()` only)

## Security and request handling

- [ ] Handle CSRF tokens if required by non-auth endpoints
- [x] Treat only 403 login responses whose JSON error contains `2FA required`
  as a challenge

## Errors and resilience

- [x] Raise `BourseDirectAuthError` (contract `AuthenticationError`) for failed
  login and failed 2FA completion instead of `BourseDirectDataError`
- [ ] Wrap malformed stored-session JSON (`json.loads` in `sessions.py`) in
  `BourseDirectDataError` so corrupt sessions stay inside the shared hierarchy
- [ ] Add comprehensive error types (e.g. `RateLimitError`)

## Documentation and tests

- [x] Document auth endpoints in `API.md`
- [x] Write unit tests for authentication and session management (21 tests passing)
- [ ] Document non-auth endpoints in `API.md`

## Discovery notes

- Auth endpoints discovered from `/apps/auth/production/auth.js` (React bundle)
- Portfolio endpoints likely under `/hub/` prefix — verify with browser inspection
- The shared portfolio page rendered, but the browser network bridge had no captured requests and reported no attached page; one resource showed HTTP 429. Do not reload or retry. Resume only with network capture attached before a normal browser navigation, and stop if blocking recurs.
- A captured login HAR showed HTTP 403 with JSON `error: "2FA required"` for an account requiring 2FA. Do not accept other 403 response bodies as a challenge; stop instead of retrying or evading the refusal.
- The verified 2FA login flow is: initial `/login`, GET active systems, GET 2FA state, validate the selected code, then POST credentials to `/login-2fa`.
- A captured browser login request shows the body uses `redirect: null` (not an empty string or a hardcoded path) and headers `Accept-Language: fr-FR,fr;q=0.9` + `Priority: u=1, i`. The client now matches this shape.
- `GET /fr/login` sets `BDSESSION` (plus F5 BIG-IP ASM WAF cookies `TS01e0816e`/`TSc774ec57027`). The login POST loads this page first to collect cookies. Missing cookies may cause a 403, while a JSON `error` containing `2FA required` is a valid 2FA challenge; distinguish them by the response body.
- The site uses AtInternet for analytics (may need to handle consent cookies)


## Quality control - 2027-01-01

- [ ] Reduce priority complexity: `_parse_position` (19), `_socket_session` (18), `_parse_order` (15), `stream_orders` (13), `list_positions` (12).
- [ ] Split `src/boursedirect_api/portfolio.py` (909 lines): parsing, WebSocket handling, and portfolio requests are currently mixed.
- [ ] Simplify the large `test_parse_full_payload` (25) and `test_list_positions_parses_snapshot` (18) tests.
- [x] Ruff and Vulture pass locally; no unused imports or significant dead code were detected.
