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
                "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
                "Origin": self.BASE_URL,
                "Referer": f"{self.BASE_URL}/fr/login",
            }
        )
        self.session.cookies.set("branding", branding, domain=".boursedirect.fr")
        self.branding = branding
        self._authenticated = False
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
            return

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
        if not cookies:
            return

        await asyncio.to_thread(
            keyring.set_password,
            self._keyring_service,
            self._username,
            json.dumps(cookies),
        )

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

    async def login(self, username: str, password: str) -> dict:
        """Login with username and password.

        Returns session data. If 2FA is required, the response will
        indicate that a 2FA code is needed.
        """
        self._username = username.strip()
        data = {
            "username": self._username,
            "password": password,
            "branding": self.branding,
            "redirect": "/fr/actualites",
        }
        result = await self._post("/login", data)
        self._authenticated = True
        await self._save_session()
        return result

    async def login_with_2fa(self, username: str, password: str) -> dict:
        """Login with 2FA enabled account.

        Returns a 2FA challenge. Use validate_totp() or validate_otp()
        to complete authentication.
        """
        self._username = username.strip()
        data = {
            "username": self._username,
            "password": password,
            "branding": self.branding,
            "redirect": "/fr/actualites",
        }
        return await self._post("/login-2fa", data)

    async def validate_totp(self, code: str, trusted_device: bool = False) -> dict:
        """Validate TOTP (authenticator app) code."""
        data = {
            "code": code,
            "branding": self.branding,
            "trusted_device": trusted_device,
        }
        result = await self._post("/two-factor/validate-totp", data)
        self._authenticated = True
        await self._save_session()
        return result

    async def validate_otp(self, code: str, trusted_device: bool = False) -> dict:
        """Validate OTP (email/SMS) code."""
        data = {
            "code": code,
            "branding": self.branding,
            "trusted_device": trusted_device,
        }
        result = await self._post("/two-factor/validate-otp", data)
        self._authenticated = True
        await self._save_session()
        return result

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
