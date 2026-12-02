# Bourse Direct API Documentation

All endpoints are under `https://www.boursedirect.fr/hub/auth/`

Endpoints were discovered by analyzing the React auth bundle at `/apps/auth/production/auth.js`.

The Python `BourseDirectClient` is asynchronous: await endpoint methods and
close it with `async with BourseDirectClient() as client` or
`await client.close()`.

The site uses a cookie-based session rather than exposing an explicit session
token. The client stores its Bourse Direct session cookies in the system
credential store via Python `keyring` after login or successful 2FA validation.
Use `restore_session(username)` to load them and `verify_session()` to check
that the restored session is still valid. `logout()` removes the saved entry.

## Authentication Flow

### Standard Login

```
POST /hub/auth/login
Body: {username, password, branding, redirect}
```

- `username`: email or account identifier (trimmed client-side)
- `password`: plain text password
- `branding`: one of `"boursedirect"`, `"ginkgo"`, `"epargne"`, `"assurance"`
- `redirect`: URL to redirect after successful login (default `/fr/actualites`)

Returns session data. If 2FA is enabled on the account, the response indicates a 2FA challenge is required.

### Login with 2FA

```
POST /hub/auth/login-2fa
Body: {username, password, branding, redirect}
```

Same body as standard login, but explicitly triggers the 2FA flow. Returns a 2FA challenge.

### TOTP Validation (Authenticator App)

```
POST /hub/auth/two-factor/validate-totp
Body: {code, branding, trusted_device}
```

- `code`: 6-digit TOTP code from authenticator app
- `trusted_device`: boolean, whether to remember this device

Completes 2FA authentication. Sets session cookies on success.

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

Completes 2FA authentication.

### 2FA State

```
GET /hub/auth/two-factor/login/state/{branding}
```

Returns current 2FA configuration for the account (e.g., whether TOTP is enabled).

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

### List Portfolios

```
GET /fr/mon-compte/portefeuilles
```

Returns an HTML page with server-side rendered portfolio cards. No dedicated JSON API endpoint exists — parse the HTML to extract portfolio data.

**React Bundle**: `/apps/portfolio/production/portfolio.js`

#### HTML Structure

Portfolios are rendered as cards inside `#cards-container`:

```html
<div id="cards-container">
  <div class="AccountCardSelector-module_card_Zt5-8 card"
       data-card="0"
       data-id="508TI00000000000EUR"
       data-testid="card-0">
    <span class="AccountCardSelector-module_assetNb_dr-TI">20 actifs</span>
    <span class="AccountCardSelector-module_accountType_4Vqxw" data-testid="card-type-0">PEA</span>
    <span class="AccountCardSelector-module_numbers_SY8Ef card-numbers" data-testid="card-numbers-0">508TI00000000000EUR</span>
    <span class="AccountCardSelector-module_accountLabel_n7GNk" data-testid="card-label-0">MR DOE John</span>
  </div>
</div>
```

#### Extraction

For each card in `#cards-container`:
- `data-id` attribute → portfolio ID (e.g., `508TI00000000000EUR`)
- `[data-testid="card-type-{n}"]` → account type (`PEA`, `CTO`, etc.)
- `.AccountCardSelector-module_assetNb_dr-TI` → asset count text (e.g., `20 actifs`)
- `[data-testid="card-label-{n}"]` → account holder label

#### Portfolio Types

| Type | Description |
|------|-------------|
| `PEA` | Plan d'Épargne en Actions (French stock savings plan) |
| `CTO` | Compte Titres Ordinaire (standard securities account) |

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

## Technical Notes

- **Session**: Cookie-based (no explicit tokens in responses). All requests use `withCredentials: "same-origin"`. The client persists cookies in the operating-system credential store using `keyring`.
- **CSRF**: The frontend uses axios with CSRF protection. For API clients, cookies handle session state.
- **Branding**: `"boursedirect"` (default), `"ginkgo"`, `"epargne"`, `"assurance"`
- **Auth bundle**: `/apps/auth/production/auth.js` — React SPA containing all auth logic
- **Portfolio bundle**: `/apps/portfolio/production/portfolio.js` — React SPA for portfolio management
- **Rate limiting**: The server may block aggressive requests. Always use delays between requests.
- **User-Agent**: Required. Requests without a browser-like User-Agent receive 403 Forbidden.
- **Headers**: Include `Accept: application/json`, `Origin`, `Referer` to mimic browser behavior.
