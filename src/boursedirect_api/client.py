"""Public Bourse Direct API client composed from focused mixins."""

from connectors_contract import Capabilities, TwoFactorMethod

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

    broker = "boursedirect"
    """Broker identifier (``connectors_contract`` convention)."""

    @property
    def capabilities(self) -> Capabilities:
        """What this connector supports (``connectors_contract``).

        Transactions and cash are not yet verified against a stable
        endpoint, so they are advertised as unsupported (see TODO.md).
        """
        return Capabilities(
            two_factor=True,
            two_factor_methods=(
                TwoFactorMethod.TOTP,
                TwoFactorMethod.SMS,
                TwoFactorMethod.EMAIL,
            ),
            session_persistence=True,
            multiple_accounts=True,
            positions=True,
            transactions=False,
            cash=False,
            portfolio_value_history=False,
        )

    async def __aenter__(self) -> "BourseDirectClient":
        return self
