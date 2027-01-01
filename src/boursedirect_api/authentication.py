"""Authentication and two-factor API mixin."""

import asyncio
from typing import Any, Optional

from .core import ClientCore
from .exceptions import BourseDirectAuthError, BourseDirectStateError


class AuthenticationMixin(ClientCore):
    """Login and second-factor operations."""

    async def _post_login(
        self, data: dict[str, Any], delay: float = 1.0
    ) -> tuple[dict[str, Any], bool]:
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
                body: dict[str, Any] = resp.json()
            except ValueError:
                resp.raise_for_status()
                raise
            if self._has_2fa_required_error(body):
                return {**body, "two_factor_required": True}, True
        resp.raise_for_status()
        result: dict[str, Any] = resp.json()
        return result, False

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
    ) -> dict[str, Any]:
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
        data: dict[str, Any] = {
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
                raise BourseDirectAuthError(
                    "Bourse Direct did not confirm authentication"
                )
            self._authenticated = True
            self.session_token = self.export_session()
        return result

    async def login_with_2fa(
        self,
        username: str,
        password: str,
        code: str,
        method: str = "totp",
        trusted_device: bool = False,
        redirect: Optional[str] = None,
    ) -> dict[str, Any]:
        """Validate a 2FA code and complete the pending login.

        The code is validated first; then the credentials are resubmitted to
        ``/login-2fa`` to establish the authenticated session. For an SMS
        method, call :meth:`generate_otp` before prompting for *code*.

        ``redirect`` mirrors the browser's ``?redirect=`` query parameter and
        is sent as ``null`` when omitted.
        """
        account = username.strip()
        if not self._two_factor_pending:
            raise BourseDirectStateError(
                "No pending 2FA challenge; call login() first"
            )
        if account != self._username:
            raise BourseDirectStateError(
                "2FA username must match the pending login"
            )

        self._authenticated = False
        if method in ("totp", "authenticator"):
            await self.validate_totp(code, trusted_device=trusted_device)
        elif method in ("sms", "otp", "email"):
            await self.validate_otp(code, trusted_device=trusted_device)
        else:
            raise BourseDirectStateError(f"Unsupported 2FA method: {method!r}")

        data: dict[str, Any] = {
            "username": account,
            "password": password,
            "branding": self.branding,
            "redirect": redirect,
        }
        result = await self._post("/login-2fa", data)
        if result.get("success") is not True:
            raise BourseDirectAuthError(
                "Bourse Direct did not confirm the 2FA login"
            )

        self._two_factor_pending = False
        self._authenticated = True
        self.session_token = self.export_session()
        return result

    async def validate_totp(
        self, code: str, trusted_device: bool = False
    ) -> dict[str, Any]:
        """Validate TOTP (authenticator app) code."""
        data: dict[str, Any] = {
            "code": code,
            "branding": self.branding,
            "trusted_device": trusted_device,
        }
        return await self._post("/two-factor/validate-totp", data)

    async def validate_otp(
        self, code: str, trusted_device: bool = False
    ) -> dict[str, Any]:
        """Validate OTP (email/SMS) code."""
        data: dict[str, Any] = {
            "code": code,
            "branding": self.branding,
            "trusted_device": trusted_device,
        }
        return await self._post("/two-factor/validate-otp", data)

    async def generate_otp(self) -> dict[str, Any]:
        """Generate and send OTP via email/SMS."""
        return await self._post(
            "/two-factor/generate-and-send-otp", {"branding": self.branding}
        )

    async def get_2fa_state(self) -> dict[str, Any]:
        """Get current 2FA configuration."""
        url = self._auth_url(f"/two-factor/login/state/{self.branding}")
        await asyncio.sleep(0.5)
        resp = await self.session.get(url)
        resp.raise_for_status()
        result: dict[str, Any] = resp.json()
        return result

    async def get_2fa_active_systems(self) -> dict[str, Any]:
        """List the account's active second-factor methods during login."""
        url = self._auth_url(
            f"/two-factor/login/active-systems/{self.branding}"
        )
        await asyncio.sleep(0.5)
        resp = await self.session.get(url)
        resp.raise_for_status()
        result: dict[str, Any] = resp.json()
        return result
