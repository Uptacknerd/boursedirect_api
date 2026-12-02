# TODO

## Authentication and session management

- [x] Discover auth API endpoints from `auth.js` bundle
- [x] Implement `BourseDirectClient` with login flow
- [x] Support 2FA (TOTP and OTP validation)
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
- [ ] Add retry logic with exponential backoff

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
- The site uses AtInternet for analytics (may need to handle consent cookies)
