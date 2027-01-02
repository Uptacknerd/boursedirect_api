# Bourse Direct API Documentation

All endpoints are under `https://www.boursedirect.fr/hub/auth/`

Endpoints were discovered by analyzing the React auth bundle at `/apps/auth/production/auth.js`.

The Python `BourseDirectClient` is asynchronous: await endpoint methods and
close it with `async with BourseDirectClient() as client` or
`await client.close()`.

The site uses a cookie-based session rather than exposing an explicit session
token. The client keeps authenticated cookies in `session_token`;
`export_session()` returns them and `set_session()` restores them. Application
code owns secure persistence. Use `verify_session()` to check that a restored
session is still valid. `logout()` clears the local cookies and in-memory
token.

## Authentication Flow

### Standard Login

```
POST /hub/auth/login
Body: {username, password, branding, redirect}
```

- `username`: email or account identifier (trimmed client-side)
- `password`: plain text password
- `branding`: one of `"boursedirect"`, `"ginkgo"`, `"epargne"`, `"assurance"`
- `redirect`: URL to redirect after successful login. Mirrors the browser's
  `?redirect=` query parameter and is sent as `null` when absent (the default).

Returns session data on success (HTTP 200). If 2FA is enabled on the
account, the server can return **HTTP 403** with a JSON body such as
`{"error":"2FA required","redirect":null,"sensitive":false}`. The client
accepts this as a 2FA challenge only when the JSON `error` field contains
`2FA required` (case-insensitive); other 403 responses raise an HTTP error.
The client adds `two_factor_required: true` to this challenge response. It
indicates that the user should proceed to 2FA validation, not that
authentication has completed.

When the response is a plain failure (`success: false` without a 2FA
challenge), `login()` raises `BourseDirectAuthError`.

**Prerequisite — load the login page first.** The server sets the
`BDSESSION` cookie (plus WAF fingerprint cookies, e.g. `TS01e0816e` /
`TSc774ec57027` from the F5 BIG-IP ASM layer) when the login page
`GET /fr/login` is fetched. The `/hub/auth/login` POST is refused with
`403 Forbidden` when those cookies are missing. The client therefore
performs a `GET /fr/login` before every login POST, exactly like a
browser that navigates to the page before submitting the form.

The request must match the browser's shape to be accepted. A captured browser
request sends:

```
POST /hub/auth/login
Content-Type: application/json
Accept: application/json, text/plain, */*
Accept-Language: fr-FR,fr;q=0.9
Origin: https://www.boursedirect.fr
Referer: https://www.boursedirect.fr/fr/login
Body: {"username": "...", "password": "...", "branding": "boursedirect", "redirect": null}
```

### Login with 2FA

After a `2FA required` response from `/login`, discover the account's enabled
methods and configuration:

```
GET /hub/auth/two-factor/login/active-systems/{branding}
GET /hub/auth/two-factor/login/state/{branding}
```

The active-systems response lists available methods and whether each is
enabled. Continue only when the state is `ACTIVATED` and an enabled method is
available. For SMS, send an OTP before asking the user for the code.

Validate the code with the corresponding endpoint below, then submit the
credentials again to finish login:

```
POST /hub/auth/login-2fa
Body: {username, password, branding, redirect}
```

The request uses the same credential body as standard login (`redirect`
defaults to `null`). The 2FA code is submitted separately to the code
validation endpoint. A successful response is `{"success":true,"redirect":"..."}`;
the client saves the session only after this final login succeeds. When the
final response is not `success: true`, `login_with_2fa()` raises
`BourseDirectAuthError`.

### TOTP Validation (Authenticator App)

```
POST /hub/auth/two-factor/validate-totp
Body: {code, branding, trusted_device}
```

- `code`: 6-digit TOTP code from authenticator app
- `trusted_device`: boolean, whether to remember this device

Validates the authenticator code. Then POST the credentials to
`/hub/auth/login-2fa` to complete login and save the authenticated session.

### OTP Generation (Email/SMS)

```
POST /hub/auth/two-factor/generate-and-send-otp
Body: {branding}
```

Generates and sends a one-time password via email or SMS.

### OTP Validation

```
POST /hub/auth/two-factor/validate-otp
Body: {code, branding, trusted_device}
```

- `code`: OTP code received via email/SMS
- `trusted_device`: boolean, whether to remember this device

Validates the one-time code. Then POST the credentials to
`/hub/auth/login-2fa` to complete login and save the authenticated session.

### Active 2FA Systems

```
GET /hub/auth/two-factor/login/active-systems/{branding}
```

Returns the account's configured 2FA systems, each system's type and enabled
state, plus device trust information. Contact details may also be included.
Use only enabled systems when offering a method to the user.

### 2FA State

```
GET /hub/auth/two-factor/login/state/{branding}
```

Returns current 2FA configuration for the account, including whether it is
`ACTIVATED`.

## Session Management

### Verify Session

```
POST /hub/auth/verify
Body: {branding}
```

Verifies the current session is valid.

### List Active Sessions

```
GET /hub/auth/sessions
```

Returns all active sessions for the account.

### Delete Session

```
DELETE /hub/auth/session/{id}
```

Deletes a specific session by ID.

### Logout

```
POST /hub/auth/logout
```

Ends the current session and clears cookies.

## Account Activities

```
GET /hub/auth/activities-v2?page={n}&types={types}
```

- `page`: page number (0-indexed)
- `types`: pipe-separated list of activity types to filter

Returns recent account activities.

## Password Management

```
POST /hub/auth/change-my-password
Body: {current_password, new_password, new_password_confirmation, branding}
```

Changes the account password.

## Account Unlock

### Request Unlock

```
POST /hub/auth/login/unlock/request
Body: {username, branding}
```

Requests an account unlock (e.g., after too many failed login attempts). Sends unlock link via email.

### Unlock with Token

```
POST /hub/auth/login/unlock
Body: {token, branding}
```

Unlocks the account using the token received via email.

### Unlock with 2FA

```
POST /hub/auth/login/unlock-2fa
Body: {token, branding}
```

Same as unlock but triggers 2FA flow.

## Portfolio Management

### Portfolio WebSocket Service

Portfolios, positions, balances and orders are all delivered over a
Socket.IO (Engine.IO v3) service:

```
wss://www.boursedirect.fr/backend/portfolio/?EIO=3&transport=websocket
```

Authentication is cookie-based (the `BDSESSION` cookie from login); the
client sends browser-like `Cookie`/`Origin`/`User-Agent` headers on the
handshake.

#### Protocol

| Packet | Direction | Meaning |
|--------|-----------|---------|
| `0` | server → client | Engine.IO open |
| `40` | client → server | Connect the default Socket.IO namespace |
| `40{...}` | server → client | Namespace connect ack |
| `42["authorized", {...}]` | server → client | Account list (`portfolios` array) |
| `42["subscribe.all", "<portfolio_id>"]` | client → server | Subscribe to one account |
| `42["balance.snapshot"/"balance.update", ...]` | server → client | Cash/portfolio valuations |
| `42["position.snapshot"/"position.update"/"position.destroy", ...]` | server → client | Position events |
| `42["order.snapshot"/"order.update", ...]` | server → client | Order events (see below) |
| `2` / `3` | server → client / client → server | Heartbeat ping/pong |

After `authorized`, the browser app emits `subscribe.all` once per account.
The server then pushes the known orders (`order.snapshot`) followed by live
updates (`order.update`) whenever an order changes. Orders belonging to the
demo account (portfolio id containing `508TI980`) are ignored by the browser
app and by this client.

#### Order Payload

Each `order.snapshot`/`order.update` event carries an order object:

```json
{
  "uuid": "order-uuid",
  "portfolio": "508TI00000000000EUR",
  "side": "buy",
  "type": "limit",
  "status": "market.filled",
  "share": {
    "isin": "FR0000120073",
    "name": "GROUPE CREDIT AGRICOLE",
    "ticker": "AC",
    "currency": "EUR",
    "mic": "XPAR",
    "market": { "mic": "XPAR", "name": "Euronext Paris" }
  },
  "quantity": { "ask": 10, "left": 0, "trade": 10 },
  "price": { "limit": 42.5, "stop": null },
  "execution_price": 42.4,
  "settlement": "cash",
  "creation_date": "2024-01-15T09:00:00",
  "validity_date": "2024-01-16T17:30:00",
  "execution_date": "2024-01-15T09:05:00",
  "trades": [
    {
      "date": "2024-01-15T09:05:00",
      "quantity": 10,
      "price": 42.4,
      "avg_price": 42.4,
      "market": { "mic": "XPAR", "name": "Euronext Paris" }
    }
  ],
  "fees": { "amount": { "total": 4.2 } },
  "FCEPlusMinusValue": null,
  "nature": "simple",
  "is_cancellable": false
}
```

The `trades` array is the per-execution transaction history rendered by the
"Transactions" tab of the web app. `order.update` mutates orders live
(partial fills append to `trades`), so consumers should upsert by `uuid`.

Known `status` values: `created`, `market.new`, `on_the_market`,
`on_the_trigger`, `to_send_to_flush`, `market.filled`, `market.cancel`.

### List Portfolios

```python
portfolios = await client.list_portfolios()
```

Returns the accounts reported by the `authorized` event of the portfolio
WebSocket (id, type, label). A dedicated REST endpoint has not been verified.

**React Bundle**: `/apps/portfolio/production/portfolio.js`

#### Portfolio Types

| Type | Description |
|------|-------------|
| `PEA` | Plan d'Épargne en Actions (French stock savings plan) |
| `CTO` | Compte Titres Ordinaire (standard securities account) |

### Transaction History (Orders)

```python
# One-shot snapshot: collects order events until the server goes quiet.
orders = await client.list_transactions("508TI00000000000EUR")
for order in orders:
    print(order.isin, order.side, order.status)
    for trade in order.trades:
        print("  ", trade.date, trade.quantity, trade.price)

# Streaming: yields each order.snapshot/order.update event as it arrives.
async for order in client.stream_orders("508TI00000000000EUR"):
    ...
```

`list_transactions()` wraps `stream_orders()` and returns orders keyed by
`uuid` (last event wins). Each `Order` exposes the parsed payload fields
(`side`, `order_type`, `status`, `isin`, `ticker`, quantities, prices,
`fees_total`, ...) plus `trades` (list of `Trade`) and the untouched
`raw` payload. `stream_orders()` stops after `settle_seconds` (default 5)
without any new event, bounded by `max_seconds` (default 60); pass
`settle_seconds=0` to disable the quiet-period stop.

### Positions

```python
# One-shot snapshot: collects position events until the server goes quiet.
positions = await client.list_positions("508TI00083376340EUR")
for position in positions:
    print(position.isin, position.ticker, position.quantity, position.valuation)

# Streaming: yields each position.snapshot/position.update event as it arrives.
async for position in client.stream_positions("508TI00083376340EUR"):
    ...
```

`list_positions()` is delivered entirely by the portfolio WebSocket
(`position.snapshot` / `position.update` / `position.destroy` events, the
same feed the browser portfolio app consumes); the previous HTML scraping
of `/fr/mon-compte/portefeuilles` has been removed. It wraps
`stream_positions()` and returns positions keyed by their `key` (last
event wins); `position.destroy` events remove positions. Each `Position`
exposes `name`, `ticker`, `market`, `currency`, `quantity` (float — the
payload carries `quantity.number` + `decimals`), `current_price`
(`share.last`), `valuation`, `pru` (`average_price.number`), `gain_loss`
(`forecast`), `gain_loss_percent` (`benchmark`), `weight`, plus `isin`,
`portfolio` (account id), `instrument_id` (the payload `key`) and
`ownership`. The same `settle_seconds`/`max_seconds` quiet-period rules
as `stream_orders()` apply.

#### Position Payload

Each `position.snapshot`/`position.update` event carries a position
object (real sample):

```json
{
  "type": "cash",
  "portfolio": "508TI00083376340EUR",
  "share": {
    "isin": "FR0014004L86",
    "name": "Dassault Aviation",
    "close": "351.600000000",
    "last": "362.600000000",
    "variation": 3.13,
    "type": "stock",
    "slug": "dassault-aviation-FR0014004L86-AM-EUR-XPAR",
    "mic": "XPAR",
    "market": {"mic": "XPAR", "name": "EURONEXT PARIS", "country": "FR"},
    "sector": "Aéronautique Espace Armement",
    "ticker": "AM",
    "currency": "EUR",
    "side": null,
    "parity": null,
    "portion": 1,
    "expression": "currency",
    "expiry_date": null,
    "nominal_amount": 0.8,
    "sinara": {"symbol": "E:AM", "exchange": "PAR"},
    "change": 1
  },
  "quantity": {"number": 1, "decimals": 2},
  "average_price": {"number": 288.85, "decimals": 3},
  "average_variation": 25.53,
  "valuation": "362.60",
  "forecast": "73.75",
  "weight": "6.07",
  "benchmark": "25.53",
  "key": "FR0014004L86-XPAR-EUR-cash",
  "ownership": "holder"
}
```

`position.destroy` events carry at least the position `key` and remove
the matching position from the snapshot. Positions belonging to the demo
account (portfolio id containing `508TI980`) are ignored.

### Balance

```python
balance = await client.get_balance("508TI00085580824EUR")
if balance is not None:
    print(balance.cash_valuation, balance.total, balance.buying_power_cash)
```

`get_balance()` collects `balance.snapshot` / `balance.update` events over
the same WebSocket session and returns the last one as a `Balance`
(`portfolio`, `cash_valuation`, `portfolio_valuation`, `total`,
`buying_power_cash`, `buying_power_srd`, `date_current`, `date_last`,
`raw`), or `None` when no balance event arrived.

#### Balance Payload

Each `balance.snapshot`/`balance.update` event carries a balance object
(real sample):

```json
{
  "portfolio": "508TI00085580824EUR",
  "date": {
    "current": "21/12",
    "current_date": "2026-12-21T17:03:02.537+01:00",
    "last": "18/12",
    "last_date": "2026-12-18T00:00:00.000+01:00"
  },
  "cash_valuation": {"current": 1832.26, "last": 1832.26, "variation": 0},
  "portfolio_valuation": {"current": 0, "last": 0, "variation": 0},
  "gain_or_loss": {"srd": {"current": 0, "last": 0, "variation": 0}},
  "liquidation": {"current": 0, "last": 0, "variation": 0},
  "buying_power": {"cash": 1832.26, "srd": 0},
  "total": {"current": 1832.26, "last": 1832.26, "variation": 0}
}
```

**Cash capability**: `get_balance()` reports the aggregate account valuation.
`get_cash()` maps that balance to one `EUR` `CashBalance`: `available` comes
from `buying_power.cash`, `total` comes from `cash_valuation`, and
`unsettled` is `None`. Bourse Direct does not expose a per-currency breakdown,
so the contract capability is enabled for this aggregate EUR representation.

### Account History (Cash Movements)

```python
movements = await client.get_cash_movements("508TI00083376340EUR")
for movement in movements:
    print(movement.operation_date, movement.operation, movement.amount)
```

`get_cash_movements()` reads the authenticated legacy HTML page
`/priv/new/historique-de-compte.php?ong=3&nc=<account>` rather than the
portfolio WebSocket. The page exposes the broker-visible history window,
currently expected to cover roughly the last 23 months. It parses the
operation date, assignment date, label, operation, quantity, price and net
amount. Trading rows are identified separately through
`AccountHistoryKind.TRADE`; callers can exclude them from a cash ledger.

The parser is tolerant of malformed legacy markup and skips rows whose two
required dates cannot be parsed. Identifiers are deterministic hashes over
all visible fields plus an occurrence index, so duplicate rows remain distinct
without relying on a broker-provided reference.

`get_cash_movements()` is an account-history operation, distinct from
`get_cash()`. The capability applies to the aggregate EUR balance supplied
by `get_cash()`; the HTML history page supplies operations but not a
per-currency balance.

#### Redux Account Object

The React app stores portfolio data in Redux with this structure:

```json
{
  "id": "508TI00000000000EUR",
  "label": "MR DOE John",
  "brand": "BDI",
  "type": "PEA",
  "role": "Titulaire",
  "holder": {
    "mnemo": "0000000",
    "name": "MR DOE John",
    "login": "welcome"
  },
  "leverage": "0",
  "vad": false,
  "markets": ["COMPTANT", "NYSE", "NASDAQ", "XETRA", "BELGE", "HOLLANDAIS", "OPCVM", "ITALIEN"],
  "balance": {
    "portfolio": "508TI00000000000EUR",
    "cash_valuation": { "current": 50.75, "last": 50.72, "variation": 0 },
    "portfolio_valuation": { "current": 84.39, "last": 83.69, "variation": 0.83 },
    "total": { "current": 1803.4, "last": 1750.12, "variation": 0.73 }
  }
}
```

#### Redux Actions

| Action | Purpose |
|--------|---------|
| `ADD_PORTFOLIO_ACCOUNT` | Adds a portfolio account to state |
| `SET_PORTFOLIO_BALANCE` | Updates portfolio balance |
| `SET_PORTFOLIO_ORDERS` | Updates orders for a portfolio |
| `SET_PORTFOLIO_POSITIONS` | Updates positions for a portfolio |
| `SET_ACCOUNT_SELECTED_ID` | Sets the active portfolio |

### Instrument Redirect

```
GET /api/instrument/redirect/{market}/{ticker}/{currency}
```

Redirects to the instrument detail page. Example: `/api/instrument/redirect/XPAR/CS/EUR`.

### Instruments Intraday Data

```
POST /hub/instruments/sheets/intraday
```

Returns intraday instrument data for the portfolio holdings.

## Error Handling

All errors derive from `connectors_contract.exceptions.ConnectorError` via
`BourseDirectError`:

| Class | Raised when |
| --- | --- |
| `BourseDirectAuthError` | Login or 2FA completion was rejected (`success` not true). Also a `connectors_contract.AuthenticationError`. |
| `BourseDirectDataError` | A response body could not be parsed or had an unexpected shape (2FA system listing, stored session data). |
| `BourseDirectStateError` | The client was used in an invalid state (no pending 2FA challenge, username mismatch, unsupported 2FA method, no enabled 2FA method). |
| `SessionPersistenceError` | The session cookie could not be saved to or read from the system keyring. |

## Technical Notes

- **Session**: Cookie-based (no explicit tokens in responses). All requests use `withCredentials: "same-origin"`. The client persists cookies in the operating-system credential store using `keyring`.
- **CSRF**: The frontend uses axios with CSRF protection. For API clients, cookies handle session state.
- **Branding**: `"boursedirect"` (default), `"ginkgo"`, `"epargne"`, `"assurance"`
- **Auth bundle**: `/apps/auth/production/auth.js` — React SPA containing all auth logic
- **Portfolio bundle**: `/apps/portfolio/production/portfolio.js` — React SPA for portfolio management
- **Rate limiting**: The server may block aggressive requests. Always use delays between requests.
- **WAF**: The site sits behind a WAF (F5 BIG-IP ASM fingerprint cookies
  `TS01e0816e` / `TSc774ec57027` are set on page loads). The `BDSESSION`
  cookie set by `GET /fr/login` is required for the login POST.
- **User-Agent**: Send a realistic browser User-Agent. This alone does not
  guarantee that a direct API request will be accepted.
- **Headers**: Include `Accept: application/json, text/plain, */*`,
  `Accept-Language: fr-FR,fr;q=0.9`, `Priority: u=1, i`, `Origin`, and
  `Referer` to mimic browser behavior.
- **403 responses**: `/hub/auth/login` may return HTTP 403 for a 2FA
  challenge. The client treats it as a challenge only when the JSON `error`
  field contains `2FA required` (case-insensitive); any other 403 response is
  raised as an HTTP error. If a non-challenge 403 persists after loading the
  login page, stop repeated CLI attempts and use the official website or
  contact Bourse Direct support. Do not try to evade the refusal with proxy
  rotation or header/fingerprint spoofing.
