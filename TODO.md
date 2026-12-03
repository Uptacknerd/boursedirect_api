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

### In progress

- [ ] Discover portfolio/account endpoints (use browser to inspect network traffic; endpoint remains unverified)

### Backlog

- [ ] Implement portfolio query methods
- [ ] Add account balance endpoint
- [ ] Add holdings/positions endpoint
- [ ] Add transaction history endpoint

## Security and request handling

- [ ] Handle CSRF tokens if required by non-auth endpoints
- [x] Treat only 403 login responses whose JSON error contains `2FA required`
  as a challenge

## Errors and resilience

- [ ] Add comprehensive error types (e.g. `AuthenticationError`, `RateLimitError`)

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
