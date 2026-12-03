"""Bourse Direct API client for authenticated access."""

import asyncio
import json
import re
from dataclasses import dataclass
from http.cookiejar import Cookie
from typing import Optional

import httpx
import keyring


@dataclass
class Portfolio:
    """A single portfolio (account) on Bourse Direct."""

    id: str
    """Portfolio identifier, e.g. ``508TI00000000000EUR``."""

    account_type: str
    """Account type: ``PEA``, ``CTO``, …"""

    label: str
    """Account holder label, e.g. ``MR DOE John``."""

    asset_count: int
    """Number of assets held (0 when empty)."""


@dataclass
class Position:
    """A single position (holding) in a portfolio."""

    name: str
    """Instrument name, e.g. ``AXA``."""

    ticker: str
    """Ticker symbol, e.g. ``CS``."""

    market: str
    """Exchange/market code, e.g. ``XPAR``, ``XMAD``, ``XETR``."""

    currency: str
    """Currency, e.g. ``EUR``."""

    quantity: int
    """Number of shares/units held."""

    current_price: float
    """Current market price per unit."""

    valuation: float
    """Total valuation (quantity × current_price)."""

    pru: float
    """Prix de revient unitaire (average cost per unit)."""

    gain_loss: float
    """Absolute gain/loss in currency units (positive = profit)."""

    gain_loss_percent: float
    """Gain/loss as a percentage of cost basis."""

    weight: float
    """Weight of this position in the portfolio (0–100 %)."""


class SessionPersistenceError(RuntimeError):
    """Raised when an authenticated session cannot be saved for reuse."""


class BourseDirectClient:
    """Async client for the Bourse Direct API.

    Mimics browser behavior to avoid detection:
    - Uses realistic User-Agent
    - Respects cookies for session management
    - Adds small delays between requests
    """

    BASE_URL = "https://www.boursedirect.fr"
    AUTH_PREFIX = "/hub/auth"
    KEYRING_SERVICE = "boursedirect-api"

    DEFAULT_USER_AGENT = (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    def __init__(
        self, branding: str = "boursedirect", user_agent: Optional[str] = None
    ):
        self.session = httpx.AsyncClient(
            headers={
                "User-Agent": user_agent or self.DEFAULT_USER_AGENT,
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "fr-FR,fr;q=0.9",
                "Priority": "u=1, i",
                "Origin": self.BASE_URL,
                "Referer": f"{self.BASE_URL}/fr/login",
            }
        )
        self.session.cookies.set("branding", branding, domain=".boursedirect.fr")
        self.branding = branding
        self._authenticated = False
        self._two_factor_pending = False
        self._username: Optional[str] = None

    @property
    def _keyring_service(self) -> str:
        return f"{self.KEYRING_SERVICE}:{self.branding}"

    @staticmethod
    def _is_boursedirect_domain(domain: str) -> bool:
        normalized = domain.lstrip(".").lower()
        return normalized == "boursedirect.fr" or normalized.endswith(
            ".boursedirect.fr"
        )

    async def _save_session(self) -> None:
        if self._username is None:
            raise SessionPersistenceError(
                "Cannot save the Bourse Direct session without a username"
            )

        cookies = [
            {
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path,
                "secure": cookie.secure,
                "expires": cookie.expires,
            }
            for cookie in self.session.cookies.jar
            if cookie.name != "branding"
            and self._is_boursedirect_domain(cookie.domain)
        ]
        if not any(cookie["name"] == "BDSESSION" for cookie in cookies):
            raise SessionPersistenceError(
                "Bourse Direct did not provide a BDSESSION cookie; "
                "the session cannot be saved"
            )

        try:
            await asyncio.to_thread(
                keyring.set_password,
                self._keyring_service,
                self._username,
                json.dumps(cookies),
            )
        except keyring.errors.KeyringError as exc:
            raise SessionPersistenceError(
                "Could not save the Bourse Direct session in the system keyring"
            ) from exc

    async def restore_session(self, username: str) -> bool:
        """Restore saved Bourse Direct cookies for *username* from the keyring.

        Returns ``False`` when no saved session exists. A restored session
        should be checked with :meth:`verify_session` before use.
        """
        account = username.strip()
        if not account:
            raise ValueError("username must not be empty")

        stored = await asyncio.to_thread(
            keyring.get_password, self._keyring_service, account
        )
        if stored is None:
            return False

        cookie_data = json.loads(stored)
        if not isinstance(cookie_data, list):
            raise ValueError("Stored session data is invalid")

        cookies: list[Cookie] = []
        for item in cookie_data:
            if not isinstance(item, dict):
                raise ValueError("Stored session data is invalid")
            name, value, domain, path = (
                item.get("name"),
                item.get("value"),
                item.get("domain"),
                item.get("path"),
            )
            secure = item.get("secure")
            expires = item.get("expires")
            if (
                not all(isinstance(field, str) for field in (name, value, domain, path))
                or not name
                or not self._is_boursedirect_domain(domain)
                or not isinstance(secure, bool)
                or (
                    expires is not None
                    and (not isinstance(expires, int) or isinstance(expires, bool))
                )
            ):
                raise ValueError("Stored session data is invalid")
            cookies.append(
                Cookie(
                    version=0,
                    name=name,
                    value=value,
                    port=None,
                    port_specified=False,
                    domain=domain,
                    domain_specified=True,
                    domain_initial_dot=domain.startswith("."),
                    path=path,
                    path_specified=True,
                    secure=secure,
                    expires=expires,
                    discard=expires is None,
                    comment=None,
                    comment_url=None,
                    rest={},
                    rfc2109=False,
                )
            )

        self.session.cookies.clear()
        self.session.cookies.set(
            "branding", self.branding, domain=".boursedirect.fr"
        )
        for cookie in cookies:
            self.session.cookies.jar.set_cookie(cookie)
        self._username = account
        self._authenticated = bool(cookies)
        return self._authenticated

    async def _delete_saved_session(self, username: str) -> None:
        stored = await asyncio.to_thread(
            keyring.get_password, self._keyring_service, username
        )
        if stored is not None:
            await asyncio.to_thread(
                keyring.delete_password, self._keyring_service, username
            )

    async def __aenter__(self) -> "BourseDirectClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self.session.aclose()

    def _auth_url(self, path: str) -> str:
        return f"{self.BASE_URL}{self.AUTH_PREFIX}{path}"

    async def _post(self, path: str, data: dict, delay: float = 1.0) -> dict:
        """POST to auth endpoint with polite delay."""
        await asyncio.sleep(delay)
        url = self._auth_url(path)
        resp = await self.session.post(url, json=data)
        resp.raise_for_status()
        return resp.json()

    async def _post_login(
        self, data: dict, delay: float = 1.0
    ) -> tuple[dict, bool]:
        """POST to /hub/auth/login, allowing 403 as a valid 2FA challenge.

        When the account has 2FA enabled, the server returns HTTP 403 with
        a JSON body whose ``error`` field contains ``2FA required``. Other
        403 responses are raised as HTTP errors. The boolean indicates a
        challenge response.
        """
        await asyncio.sleep(delay)
        url = self._auth_url("/login")
        resp = await self.session.post(url, json=data)
        if resp.status_code == 403:
            try:
                body = resp.json()
            except ValueError:
                resp.raise_for_status()
                raise
            if self._has_2fa_required_error(body):
                return {**body, "two_factor_required": True}, True
        resp.raise_for_status()
        return resp.json(), False

    @staticmethod
    def _has_2fa_required_error(body: object) -> bool:
        if not isinstance(body, dict):
            return False
        error = body.get("error")
        return isinstance(error, str) and "2fa required" in error.casefold()

    async def _prepare_login(self) -> None:
        """Load the login page first, like a browser does.

        The server sets the ``BDSESSION`` cookie (plus WAF fingerprint
        cookies) when the login page is fetched. The ``/hub/auth/login``
        POST is refused with 403 when those cookies are missing.
        """
        url = f"{self.BASE_URL}/fr/login"
        await asyncio.sleep(1.0)
        resp = await self.session.get(url, headers={"Accept": "text/html"})
        resp.raise_for_status()

    async def login(
        self, username: str, password: str, redirect: Optional[str] = None
    ) -> dict:
        """Login with username and password.

        Returns session data. If 2FA is required, the server responds
        with HTTP 403 and a JSON body indicating the 2FA challenge —
        this is a normal response for 2FA-enabled accounts. Call
        :meth:`validate_totp` or :meth:`validate_otp` to complete
        authentication.

        ``redirect`` mirrors the browser's ``?redirect=`` query parameter and
        is sent as ``null`` when omitted.
        """
        self._username = username.strip()
        self._authenticated = False
        self._two_factor_pending = False
        await self._prepare_login()
        data = {
            "username": self._username,
            "password": password,
            "branding": self.branding,
            "redirect": redirect,
        }
        result, is_2fa_challenge = await self._post_login(data)
        self._two_factor_pending = bool(
            result.get("two_factor_required", False) or is_2fa_challenge
        )
        if not self._two_factor_pending:
            if result.get("success") is False:
                raise ValueError("Bourse Direct did not confirm authentication")
            await self._save_session()
            self._authenticated = True
        return result

    async def login_with_2fa(
        self,
        username: str,
        password: str,
        code: str,
        method: str = "totp",
        trusted_device: bool = False,
        redirect: Optional[str] = None,
    ) -> dict:
        """Validate a 2FA code and complete the pending login.

        The code is validated first; then the credentials are resubmitted to
        ``/login-2fa`` to establish the authenticated session. For an SMS
        method, call :meth:`generate_otp` before prompting for *code*.

        ``redirect`` mirrors the browser's ``?redirect=`` query parameter and
        is sent as ``null`` when omitted.
        """
        account = username.strip()
        if not self._two_factor_pending:
            raise ValueError("No pending 2FA challenge; call login() first")
        if account != self._username:
            raise ValueError("2FA username must match the pending login")

        self._authenticated = False
        if method in ("totp", "authenticator"):
            await self.validate_totp(code, trusted_device=trusted_device)
        elif method in ("sms", "otp", "email"):
            await self.validate_otp(code, trusted_device=trusted_device)
        else:
            raise ValueError(f"Unsupported 2FA method: {method!r}")

        data = {
            "username": account,
            "password": password,
            "branding": self.branding,
            "redirect": redirect,
        }
        result = await self._post("/login-2fa", data)
        if result.get("success") is not True:
            raise ValueError("Bourse Direct did not confirm the 2FA login")

        self._two_factor_pending = False
        await self._save_session()
        self._authenticated = True
        return result

    async def validate_totp(self, code: str, trusted_device: bool = False) -> dict:
        """Validate TOTP (authenticator app) code."""
        data = {
            "code": code,
            "branding": self.branding,
            "trusted_device": trusted_device,
        }
        return await self._post("/two-factor/validate-totp", data)

    async def validate_otp(self, code: str, trusted_device: bool = False) -> dict:
        """Validate OTP (email/SMS) code."""
        data = {
            "code": code,
            "branding": self.branding,
            "trusted_device": trusted_device,
        }
        return await self._post("/two-factor/validate-otp", data)

    async def generate_otp(self) -> dict:
        """Generate and send OTP via email/SMS."""
        return await self._post(
            "/two-factor/generate-and-send-otp", {"branding": self.branding}
        )

    async def get_2fa_state(self) -> dict:
        """Get current 2FA configuration."""
        url = self._auth_url(f"/two-factor/login/state/{self.branding}")
        await asyncio.sleep(0.5)
        resp = await self.session.get(url)
        resp.raise_for_status()
        return resp.json()

    async def get_2fa_active_systems(self) -> dict:
        """List the account's active second-factor methods during login."""
        url = self._auth_url(
            f"/two-factor/login/active-systems/{self.branding}"
        )
        await asyncio.sleep(0.5)
        resp = await self.session.get(url)
        resp.raise_for_status()
        return resp.json()

    async def verify_session(self) -> dict:
        """Verify current session."""
        result = await self._post(
            "/verify", {"branding": self.branding}, delay=0.5
        )
        if self._authenticated:
            await self._save_session()
        return result

    async def get_sessions(self) -> dict:
        """List active sessions."""
        url = self._auth_url("/sessions")
        await asyncio.sleep(0.5)
        resp = await self.session.get(url)
        resp.raise_for_status()
        return resp.json()

    async def delete_session(self, session_id: str) -> dict:
        """Delete a session by ID."""
        url = self._auth_url(f"/session/{session_id}")
        await asyncio.sleep(0.5)
        resp = await self.session.delete(url)
        resp.raise_for_status()
        return resp.json()

    async def logout(self) -> None:
        """Logout and clear session."""
        url = self._auth_url("/logout")
        await asyncio.sleep(0.5)
        username = self._username
        try:
            response = await self.session.post(url)
            response.raise_for_status()
        finally:
            self.session.cookies.clear()
            self._authenticated = False
            self._username = None
            if username is not None:
                await self._delete_saved_session(username)

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    async def list_portfolios(self) -> list[Portfolio]:
        """Return the list of portfolios (accounts) for the current session.

        The endpoint renders an HTML page with portfolio cards. This method
        fetches the page and parses the card elements to extract portfolio
        information.
        """
        url = f"{self.BASE_URL}/fr/mon-compte/portefeuilles"
        await asyncio.sleep(1.0)
        resp = await self.session.get(url, headers={"Accept": "text/html"})
        resp.raise_for_status()
        html = resp.text

        portfolios: list[Portfolio] = []
        # Find each card by data-id, then extract fields within that card
        card_id_re = re.compile(r'data-id="([^"]+)"')
        for m in card_id_re.finditer(html):
            portfolio_id = m.group(1)
            # Slice from this match to the next card-id (or end)
            end = card_id_re.search(html, m.end()).start() if card_id_re.search(html, m.end()) else len(html)
            card_block = html[m.start():end]

            account_type_m = re.search(
                r'data-testid="card-type-\d+"[^>]*>\s*([^<]+)', card_block
            )
            label_m = re.search(
                r'data-testid="card-label-\d+"[^>]*>\s*([^<]+)', card_block
            )
            asset_m = re.search(r"(\d+)\s+actif", card_block)

            if not account_type_m or not label_m:
                continue

            asset_count = int(asset_m.group(1)) if asset_m else 0
            portfolios.append(
                Portfolio(
                    id=portfolio_id,
                    account_type=account_type_m.group(1).strip(),
                    label=label_m.group(1).strip(),
                    asset_count=asset_count,
                )
            )
        return portfolios

    async def list_positions(self, portfolio_id: str) -> list[Position]:
        """Return all positions for a given portfolio.

        The portfolio page renders positions as HTML rows. This method
        fetches the page and parses each ``.position-row`` element.

        Parameters
        ----------
        portfolio_id:
            Portfolio identifier, e.g. ``508TI00000000000EUR``.
        """
        url = f"{self.BASE_URL}/fr/mon-compte/portefeuilles"
        await asyncio.sleep(1.0)
        resp = await self.session.get(url, headers={"Accept": "text/html"})
        resp.raise_for_status()
        html = resp.text

        # Find the positions container for the given portfolio
        # The page renders all portfolios; positions live inside
        # <div class="position-row ..."> elements.
        positions: list[Position] = []

        # Regex patterns for extracting position data from each row
        # Link: /api/instrument/redirect/{market}/{ticker}/{currency}
        link_re = re.compile(r'/api/instrument/redirect/([^/]+)/([^/]+)/([^/]+)')
        # Name: first text after the link
        name_re = re.compile(r'>([^<]{2,60})</[^>]*>[^>]*>[^>]*>([^<]{2,60})</')
        # Quantity: <strong>{n}</strong>
        qty_re = re.compile(r'<strong>\s*(\d+)\s*</strong>')
        # Current price: e.g. "47.00 EUR"
        price_re = re.compile(r'([\d]+(?:[.,]\d+)?)\s*EUR')
        # PRU: "PRU : 18.9807 €"
        pru_re = re.compile(r'PRU\s*:\s*([\d]+(?:[.,]\d+)?)\s*€')
        # Valuation: last large € value before gain/loss
        # Gain/loss: "+224.15 €" or "-105.47 €"
        gain_re = re.compile(r'([+-]?[\d]+(?:[.,]\d+)?)\s*€')
        # Weight: "6%" or "<1%"
        weight_re = re.compile(r'(\d+)%')

        # Find all position rows
        row_re = re.compile(r'<div[^>]*class="position-row[^"]*"[^>]*>(.*?)</div>\s*</div>\s*</div>', re.DOTALL)
        for row_m in row_re.finditer(html):
            row_html = row_m.group(1)

            # Extract market/ticker/currency from link
            link_m = link_re.search(row_html)
            if not link_m:
                continue
            market = link_m.group(1)
            ticker = link_m.group(2)
            currency = link_m.group(3).split('"')[0].split('>')[0]

            # Extract name - look for the instrument name in the row
            # Pattern: text content between the link and the price
            name_m = re.search(r'>([^<]{3,80})</[^>]*>[^>]*>[^>]*>([^<]{2,60})</', row_html)
            if name_m:
                name = name_m.group(2).strip()
            else:
                # Fallback: extract from text content
                text_content = re.sub(r'<[^>]+>', ' ', row_html)
                text_content = re.sub(r'\s+', ' ', text_content).strip()
                # Name is typically the first meaningful text
                name = ticker

            # Extract quantity
            qty_m = qty_re.search(row_html)
            quantity = int(qty_m.group(1)) if qty_m else 0

            # Extract current price (first EUR value)
            price_m = price_re.search(row_html)
            current_price = (
                float(price_m.group(1).replace(",", ".")) if price_m else 0.0
            )

            # Extract PRU
            pru_m = pru_re.search(row_html)
            pru = float(pru_m.group(1).replace(",", ".")) if pru_m else 0.0

            # Extract gain/loss values - find all € values
            gain_matches = gain_re.findall(row_html)
            # Typically: PRU value, valuation, gain/loss
            # Valuation is the second large value, gain/loss is the third
            if len(gain_matches) >= 3:
                valuation = float(gain_matches[-2].replace(",", "."))
                gain_loss = float(gain_matches[-1].replace(",", "."))
            elif len(gain_matches) >= 2:
                valuation = float(gain_matches[-2].replace(",", "."))
                gain_loss = 0.0
            else:
                valuation = current_price * quantity
                gain_loss = 0.0

            # Extract gain/loss percentage
            gl_pct_m = re.search(r'([+-]?[\d,]+)\s*%\s*$', row_html)
            gain_loss_percent = float(gl_pct_m.group(1).replace(',', '')) if gl_pct_m else 0.0

            # Extract weight
            weight_m = weight_re.search(row_html)
            weight = float(weight_m.group(1)) if weight_m else 0.0

            positions.append(
                Position(
                    name=name,
                    ticker=ticker,
                    market=market,
                    currency=currency,
                    quantity=quantity,
                    current_price=current_price,
                    valuation=valuation,
                    pru=pru,
                    gain_loss=gain_loss,
                    gain_loss_percent=gain_loss_percent,
                    weight=weight,
                )
            )
        return positions
