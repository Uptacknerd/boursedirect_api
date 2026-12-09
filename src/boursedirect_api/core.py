"""Shared HTTP transport and state for the API client mixins."""

import asyncio
from abc import ABC, abstractmethod
from typing import Any, Optional

import httpx


class ClientCore(ABC):
    """Common client state and HTTP transport."""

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

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self.session.aclose()

    def _auth_url(self, path: str) -> str:
        return f"{self.BASE_URL}{self.AUTH_PREFIX}{path}"

    async def _post(
        self, path: str, data: dict[str, Any], delay: float = 1.0
    ) -> dict[str, Any]:
        """POST to auth endpoint with polite delay."""
        await asyncio.sleep(delay)
        url = self._auth_url(path)
        resp = await self.session.post(url, json=data)
        resp.raise_for_status()
        result: dict[str, Any] = resp.json()
        return result

    @abstractmethod
    async def _save_session(self) -> None:
        """Persist authenticated cookies for the current account."""
