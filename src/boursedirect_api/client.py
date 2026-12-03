"""Public Bourse Direct API client composed from focused mixins."""

from .authentication import AuthenticationMixin
from .portfolio import Portfolio, PortfolioMixin, Position
from .sessions import SessionManagementMixin, SessionPersistenceError

__all__ = [
    "BourseDirectClient",
    "Portfolio",
    "Position",
    "SessionPersistenceError",
]


class BourseDirectClient(
    AuthenticationMixin, SessionManagementMixin, PortfolioMixin
):
    """Async client for the Bourse Direct API.

    Mimics browser behavior to avoid detection:
    - Uses realistic User-Agent
    - Respects cookies for session management
    - Adds small delays between requests
    """

    async def __aenter__(self) -> "BourseDirectClient":
        return self
