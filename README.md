# boursedirect-api

Asynchronous Python client for the Bourse Direct API.

Mimics browser behavior to avoid detection — uses realistic headers, cookies, and polite delays between requests.

## Installation

```bash
pip install -e .
```

## Usage

### Basic Login with 2FA

```python
import asyncio

from boursedirect_api import BourseDirectClient

async def main():
    async with BourseDirectClient() as client:
        username = "username"
        password = "password"
        result = await client.login(username, password)

        if result.get("two_factor_required"):
            systems = await client.get_2fa_active_systems()
            state = await client.get_2fa_state()
            if state.get("state") != "ACTIVATED":
                raise RuntimeError("2FA is not activated")

            enabled = [
                system["type"]
                for system in systems["systems"]
                if system.get("enabled") is True
            ]
            if "totp" in enabled:
                method = "totp"
            elif "sms" in enabled:
                method = "sms"
            else:
                raise RuntimeError("No supported 2FA method is enabled")
            if method == "sms":
                await client.generate_otp()
                code = input("SMS code: ")
            else:
                code = input("Authenticator code: ")

            result = await client.login_with_2fa(
                username, password, code, method=method
            )

        # Access authenticated endpoints
        sessions = await client.get_sessions()
        # Print only non-sensitive identifiers; the raw response may carry
        # session details that should not end up in a terminal scrollback.
        print([s.get("id") for s in sessions.get("sessions", [])])

asyncio.run(main())
```

The client uses a shared `httpx.AsyncClient`; use it as an async context
manager or call `await client.close()` when finished. All endpoint methods,
including `logout()`, are coroutines and must be awaited.

### Saving and Restoring Sessions

The website maintains authentication in cookies rather than returning an
explicit session token. The client keeps the authenticated cookies in
`session_token`; application code owns secure persistence and passes them back
with `set_session()`. Passwords are not stored by the client.

```python
async with BourseDirectClient() as client:
    client.set_session(load_secure_session_token())
    if client.authenticated:
        await client.verify_session()
    else:
        result = await client.login("username", "password")
        if result.get("two_factor_required"):
            await client.get_2fa_active_systems()
            await client.get_2fa_state()
            await client.login_with_2fa(
                "username", "password", "123456", method="totp"
            )
    save_secure_session_token(client.session_token)
```

`export_session()` returns the cookies in the same shape accepted by
`set_session()`. Verify a restored session before using it, since the server
may have expired it. `logout()` clears local cookies and the in-memory token.

### Session Management

```python
async def manage_sessions(client):
    if client.authenticated:
        sessions = await client.get_sessions()

    await client.verify_session()
    await client.delete_session("session-id")
    state = await client.get_2fa_state()
    await client.logout()
```

### Portfolio Accounts

```python
async with BourseDirectClient() as client:
    portfolios = await client.list_portfolios()
    for portfolio in portfolios:
        print(
            portfolio.name,
            portfolio.account_type,
            portfolio.label,
            portfolio.asset_count,
        )
```

`list_portfolios()` connects to Bourse Direct's Socket.IO portfolio service
(`wss://www.boursedirect.fr/backend/portfolio/?EIO=3&transport=websocket`)
using the authenticated session cookies and reads the `authorized` event.
The account number is available as both `name` and `id`. The event does not
include asset counts, so `asset_count` is `0`.

### Transaction History

```python
async with BourseDirectClient() as client:
    orders = await client.list_transactions("508TI00000000000EUR")
    for order in orders:
        print(order.isin, order.side, order.status)
        for trade in order.trades:
            print(trade.date, trade.quantity, trade.price)
```

`list_transactions()` subscribes to the portfolio WebSocket (`subscribe.all`)
and collects the `order.snapshot`/`order.update` events until the server goes
quiet. Each `Order` carries the parsed order fields plus a `trades` list —
the per-execution transaction history shown in the web app's "Transactions"
tab. For live monitoring, use the `stream_orders()` async generator instead;
it yields each order event as it arrives.

Both methods accept optional `from_date`/`to_date` keyword arguments
(`datetime.date` or ISO date strings). Bourse Direct pushes the full order
history, so filtering happens client-side: an order is kept when any of its
trades falls within the inclusive window, and its `trades` list is trimmed
to that window. This enables incremental transaction sync without extra
broker round-trips.

### Positions and Balance

```python
async with BourseDirectClient() as client:
    positions = await client.list_positions("508TI00012345678EUR")
    for position in positions:
        print(position.isin, position.ticker, position.quantity, position.valuation)

    balance = await client.get_balance("508TI00087654321EUR")
    if balance is not None:
        print(balance.cash_valuation, balance.total)

    movements = await client.get_cash_movements("508TI00012345678EUR")
    for movement in movements:
        print(movement.operation_date, movement.operation, movement.amount)
```

`list_positions()` collects the `position.snapshot`/`position.update` events
over the same portfolio WebSocket (the previous HTML scraping of the
portfolio page has been removed); `position.destroy` events remove
positions. For live monitoring, use the `stream_positions()` async generator.
`get_balance()` returns the last `balance.snapshot`/`balance.update` event as
a `Balance`. `get_cash()` maps its aggregate EUR valuation to one
`CashBalance`; `get_cash_movements()` reads the authenticated server-rendered
account history page, whose visible window is expected to cover roughly the
last 23 months. See `API.md` for the full payload samples and limitations.

### Custom Configuration

```python
# Custom branding (ginkgo, epargne, assurance)
client = BourseDirectClient(branding="ginkgo")

# Custom User-Agent
client = BourseDirectClient(user_agent="CustomAgent/1.0")
```

## Capabilities

The client advertises its supported features through the
[`connectors_contract`](../../connectors-contract) `Capabilities`
descriptor, so generic connector consumers can check what is available
before calling an operation:

```python
from boursedirect_api import BourseDirectClient

client = BourseDirectClient()
print(client.broker)        # "boursedirect"
print(client.capabilities)
# Capabilities(
#     two_factor=True,
#     two_factor_methods=(TOTP, SMS, EMAIL),
#     session_persistence=True,    # cookies stored in the system keyring
#     multiple_accounts=True,      # PEA, CTO, ...
#     positions=True,
#     transactions=True,           # order.snapshot events over the portfolio WebSocket
#     cash=True,                   # aggregate EUR balance
#     portfolio_value_history=False,
#     transaction_sync_modes=("full", "incremental"),  # incremental filters trades client-side
# )
```

## Error Handling

Login and 2FA failures raise `BourseDirectAuthError`, so generic consumers can
catch `connectors_contract.AuthenticationError`. Invalid response payloads
raise `BourseDirectDataError`, misuse of the client raises
`BourseDirectStateError`, and keyring problems raise `SessionPersistenceError`.
All of them derive from `BourseDirectError`
(`connectors_contract.ConnectorError`).

## Project Structure

```
boursedirect_api/
├── src/
│   └── boursedirect_api/
└── tests/
```

## Running Tests

```bash
pip install -e ".[test]"
pytest
python -m pip install ruff
ruff check src tests
```

## Anti-Detection Measures

The client implements several measures to avoid being detected as a scraper:

- **Realistic User-Agent**: Mimics Chrome browser
- **Browser headers**: Includes Accept, Accept-Language, Origin, Referer
- **Polite delays**: 1.0s between POST requests and 0.5s between GET/DELETE requests
- **Cookie-based sessions**: Uses the same session mechanism as the browser
- **Minimal request rate**: No aggressive polling or parallel requests

## Technical Notes

- Auth endpoints are under `https://www.boursedirect.fr/hub/auth/`
- Portfolio accounts are sent over Socket.IO using Engine.IO v3
- Session is maintained via cookies (no explicit tokens)
- The login form is a React app loaded from `/apps/auth/production/auth.js`
- Branding values: `boursedirect`, `ginkgo`, `epargne`, `assurance`
