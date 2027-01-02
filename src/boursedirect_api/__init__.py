"""Bourse Direct API client."""

from .account_history import AccountHistoryKind, AccountHistoryMovement
from .client import (
    BourseDirectClient,
    Order,
    Portfolio,
    Position,
    PortfolioSnapshot,
    Trade,
)
from .exceptions import (
    BourseDirectAuthError,
    BourseDirectDataError,
    BourseDirectError,
    BourseDirectStateError,
    SessionPersistenceError,
)
from .portfolio import Balance

__all__ = [
    "AccountHistoryKind",
    "AccountHistoryMovement",
    "Balance",
    "BourseDirectAuthError",
    "BourseDirectClient",
    "BourseDirectDataError",
    "BourseDirectError",
    "BourseDirectStateError",
    "Order",
    "Portfolio",
    "PortfolioSnapshot",
    "Position",
    "SessionPersistenceError",
    "Trade",
]
__version__ = "0.1.0"
