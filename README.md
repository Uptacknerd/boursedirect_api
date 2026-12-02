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
        # Login with 2FA enabled account
        await client.login_with_2fa("username", "password")

        # Complete 2FA with TOTP (authenticator app)
        await client.validate_totp("123456")

        # Or use OTP sent via email/SMS
        # await client.generate_otp()
        # await client.validate_otp("654321")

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
explicit session token. After login or successful 2FA validation, the client
saves Bourse Direct cookies to the system credential store through Python
`keyring`; passwords are not stored.

```python
async with BourseDirectClient() as client:
    if await client.restore_session("username"):
        await client.verify_session()
    else:
        await client.login_with_2fa("username", "password")
        await client.validate_totp("123456")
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

### Custom Configuration

```python
# Custom branding (ginkgo, epargne, assurance)
client = BourseDirectClient(branding="ginkgo")

# Custom User-Agent
client = BourseDirectClient(user_agent="CustomAgent/1.0")
```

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
