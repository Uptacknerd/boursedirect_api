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
        print(sessions)

asyncio.run(main())
```

The client uses a shared `httpx.AsyncClient`; use it as an async context
manager or call `await client.close()` when finished. All endpoint methods,
including `logout()`, are coroutines and must be awaited.

### Saving and Restoring Sessions

The website maintains authentication in cookies rather than returning an
explicit session token. The client saves Bourse Direct cookies to the system
credential store through Python `keyring` after the final login response
confirms success; passwords are not stored. Saving requires the `BDSESSION`
cookie and a working keyring backend; the client reports an error rather than
claiming success if persistence fails.

```python
async with BourseDirectClient() as client:
    if await client.restore_session("username"):
        await client.verify_session()
    else:
        result = await client.login("username", "password")
        if result.get("two_factor_required"):
            await client.get_2fa_active_systems()
            await client.get_2fa_state()
            await client.login_with_2fa(
                "username", "password", "123456", method="totp"
            )
```

`restore_session()` loads cookies locally and returns `False` when none are
saved. Verify the restored session before using it, since the server may have
expired it. `logout()` clears local cookies and removes the saved entry.
Keyring requires a working operating-system credential-store backend.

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

`list_portfolios()` reads the account number and available card metadata
(account type, holder label, and asset count) from the portfolio page. The
account number is available as both `name` and `id`.

### Custom Configuration

```python
# Custom branding (ginkgo, epargne, assurance)
client = BourseDirectClient(branding="ginkgo")

# Custom User-Agent
client = BourseDirectClient(user_agent="CustomAgent/1.0")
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
- Session is maintained via cookies (no explicit tokens)
- The login form is a React app loaded from `/apps/auth/production/auth.js`
- Branding values: `boursedirect`, `ginkgo`, `epargne`, `assurance`
