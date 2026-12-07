"""Bourse Direct exception hierarchy.

All errors are rooted on the shared ``connectors_contract`` bases so
generic connector consumers can catch them.
"""

from connectors_contract.exceptions import (
    AuthenticationError,
    ConnectorDataError,
    ConnectorError,
)

__all__ = [
    "BourseDirectError",
    "BourseDirectAuthError",
    "BourseDirectDataError",
    "BourseDirectStateError",
    "SessionPersistenceError",
]


class BourseDirectError(ConnectorError):
    """Base class for all Bourse Direct API errors."""


class BourseDirectAuthError(BourseDirectError, AuthenticationError):
    """Authentication with Bourse Direct failed or is incomplete."""


class BourseDirectDataError(BourseDirectError, ConnectorDataError):
    """A Bourse Direct response could not be parsed or was invalid."""


class BourseDirectStateError(BourseDirectError):
    """The client was used in an invalid state (missing pending login, etc.)."""


class SessionPersistenceError(BourseDirectError):
    """Raised when an authenticated session cannot be saved for reuse."""