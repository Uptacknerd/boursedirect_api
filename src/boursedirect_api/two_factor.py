"""Helpers for interpreting Bourse Direct second-factor methods."""

from collections.abc import Mapping
from typing import Optional

from .exceptions import BourseDirectDataError, BourseDirectStateError


_TWO_FACTOR_TYPES = {
    "totp": "totp",
    "authenticator": "totp",
    "sms": "sms",
    "otp": "sms",
    "email": "sms",
}


def normalize_2fa_method(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return _TWO_FACTOR_TYPES.get(value.casefold())


def get_enabled_2fa_methods(active_systems: object) -> list[str]:
    if not isinstance(active_systems, Mapping):
        raise BourseDirectDataError(
            "Bourse Direct returned an invalid 2FA systems response"
        )
    systems = active_systems.get("systems")
    if not isinstance(systems, list):
        raise BourseDirectDataError(
            "Bourse Direct returned an invalid 2FA systems response"
        )

    methods = []
    for system in systems:
        if not isinstance(system, Mapping):
            raise BourseDirectDataError(
                "Bourse Direct returned an invalid 2FA system"
            )
        if system.get("enabled") is not True:
            continue
        method = normalize_2fa_method(system.get("type"))
        if method is None:
            raise BourseDirectDataError(
                "Bourse Direct enabled an unsupported 2FA method"
            )
        if method not in methods:
            methods.append(method)
    if not methods:
        raise BourseDirectStateError(
            "No supported 2FA method is enabled for this account"
        )
    return methods
