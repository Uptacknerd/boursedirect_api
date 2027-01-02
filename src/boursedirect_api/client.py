"""Public Bourse Direct API client composed from focused mixins."""

from connectors_contract import Capabilities, TwoFactorMethod

from .account_history import AccountHistoryMixin
from .authentication import AuthenticationMixin
from .portfolio import (
    Balance,
    Order,
    Portfolio,
    PortfolioMixin,
    PortfolioSnapshot,
    Position,
    Trade,
)
from .sessions import SessionManagementMixin

__all__ = [
    "Balance",
    "BourseDirectClient",
    "Order",
    "Portfolio",
    "PortfolioSnapshot",
    "Position",
    "Trade",
]


class BourseDirectClient(
    AuthenticationMixin, SessionManagementMixin, AccountHistoryMixin, PortfolioMixin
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

        Transactions are delivered by the portfolio Socket.IO service
        (``order.snapshot``/``order.update`` events with per-execution
        ``trades``). Cash is exposed as the aggregate EUR balance carried
        by ``balance.snapshot``/``balance.update``.
        """
        return Capabilities(
            two_factor=True,
            two_factor_methods=(
                TwoFactorMethod.TOTP,
                TwoFactorMethod.SMS,
                TwoFactorMethod.EMAIL,
            ),
            session_persistence=False,
            multiple_accounts=True,
            positions=True,
            transactions=True,
            # Both modes are achievable: BD pushes the full history over
            # Socket.IO and "incremental" is implemented client-side by
            # filtering trades by date (from_date/to_date).
            transaction_sync_modes=("full", "incremental"),
            cash=True,
            portfolio_value_history=False,
            fractional_positions=False,
            currency_decimal_places=2,
        )

    async def __aenter__(self) -> "BourseDirectClient":
        return self
