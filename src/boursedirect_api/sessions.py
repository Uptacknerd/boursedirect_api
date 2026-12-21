"""Session persistence and management mixin."""

import asyncio
import json
from http.cookiejar import Cookie
from typing import Callable, Optional

import keyring
import keyring.errors

from .core import ClientCore
from .exceptions import BourseDirectDataError, BourseDirectStateError, SessionPersistenceError


class SessionManagementMixin(ClientCore):
    """Keyring persistence and authenticated-session operations."""

    @property
    def _keyring_service(self) -> str:
        return f"{self.KEYRING_SERVICE}:{self.branding}"

    def set_keyring_transformer(
        self,
        encrypt: Optional[Callable[[str], str]] = None,
        decrypt: Optional[Callable[[str], str]] = None,
    ) -> None:
        """Install envelope encryption for keyring deposits.

        When set, values are passed through *encrypt* before
        ``keyring.set_password`` and through *decrypt* after
        ``keyring.get_password``, so the OS keyring only ever stores
        ciphertext. Legacy plaintext entries are still readable when
        *decrypt* falls back to returning the stored value unchanged.

        Recommended in production: without a transformer, the ``BDSESSION``
        session cookie is deposited in the OS keyring in plaintext (see
        :meth:`_save_session`). The portfolio manager Django application
        installs ``encrypt_for_keyring``/``decrypt_from_keyring`` from
        ``trading_accounts.encryption``.
        """
        self._keyring_encrypt = encrypt
        self._keyring_decrypt = decrypt

    def _seal_for_keyring(self, payload: str) -> str:
        encrypt = getattr(self, "_keyring_encrypt", None)
        return encrypt(payload) if encrypt else payload

    def _unseal_from_keyring(self, stored: str) -> str:
        decrypt = getattr(self, "_keyring_decrypt", None)
        return decrypt(stored) if decrypt else stored

    @staticmethod
    def _is_boursedirect_domain(domain: str) -> bool:
        normalized = domain.lstrip(".").lower()
        return normalized == "boursedirect.fr" or normalized.endswith(
            ".boursedirect.fr"
        )

    async def _save_session(self) -> None:
        """Persist the authenticated Bourse Direct cookies to the OS keyring.

        By default the cookie payload (including the ``BDSESSION`` session
        cookie) is stored in the OS keyring **in plaintext**. The OS keyring
        is not a substitute for encryption: anyone or anything able to read
        the user's keyring can recover a usable session token from it.

        For production use, install an envelope-encryption transformer with
        :meth:`set_keyring_transformer` so only ciphertext ever reaches the
        keyring. The portfolio manager Django application already does this,
        wiring ``trading_accounts.encryption.encrypt_for_keyring`` /
        ``decrypt_from_keyring`` through ``set_keyring_transformer``.
        """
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
                self._seal_for_keyring(json.dumps(cookies)),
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
            raise BourseDirectStateError("username must not be empty")

        stored = await asyncio.to_thread(
            keyring.get_password, self._keyring_service, account
        )
        if stored is None:
            return False

        cookie_data = json.loads(self._unseal_from_keyring(stored))
        if not isinstance(cookie_data, list):
            raise BourseDirectDataError("Stored session data is invalid")

        cookies: list[Cookie] = []
        for item in cookie_data:
            if not isinstance(item, dict):
                raise BourseDirectDataError("Stored session data is invalid")
            name, value, domain, path = (
                item.get("name"),
                item.get("value"),
                item.get("domain"),
                item.get("path"),
            )
            secure = item.get("secure")
            expires = item.get("expires")
            if (
                not isinstance(name, str)
                or not isinstance(value, str)
                or not isinstance(domain, str)
                or not isinstance(path, str)
                or not name
                or not self._is_boursedirect_domain(domain)
                or not isinstance(secure, bool)
                or (
                    expires is not None
                    and (not isinstance(expires, int) or isinstance(expires, bool))
                )
            ):
                raise BourseDirectDataError("Stored session data is invalid")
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
