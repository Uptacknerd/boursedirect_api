"""Bourse Direct API client."""

from .client import (
    BourseDirectClient,
    Order,
    Portfolio,
    Position,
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
    "Balance",
    "BourseDirectAuthError",
    "BourseDirectClient",
    "BourseDirectDataError",
    "BourseDirectError",
    "BourseDirectStateError",
    "Order",
    "Portfolio",
    "Position",
    "SessionPersistenceError",
    "Trade",
]
__version__ = "0.1.0"
