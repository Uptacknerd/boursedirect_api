"""Tests for the boursedirect_api exception hierarchy.

boursedirect_api errors must be rooted on the shared
``connectors_contract`` exception bases so that generic connector
consumers can catch them. Bare ``ValueError`` raises for invalid
responses, unsupported/missing 2FA methods, unconfirmed authentication,
missing pending challenges, and username mismatches must be replaced by
the dedicated classes below.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import keyring
import pytest
from connectors_contract.exceptions import (
    AuthenticationError,
    ConnectorDataError,
    ConnectorError,
)

from boursedirect_api import (
    BourseDirectAuthError,
    BourseDirectDataError,
    BourseDirectError,
    BourseDirectStateError,
    SessionPersistenceError,
)
from boursedirect_api.client import BourseDirectClient
from boursedirect_api.two_factor import get_enabled_2fa_methods


def mock_response(data):
    response = MagicMock()
    response.json.return_value = data
    response.raise_for_status = MagicMock()
    return response


def challenge_response():
    return httpx.Response(
        403,
        json={"error": "2FA required"},
        request=httpx.Request(
            "POST", "https://www.boursedirect.fr/hub/auth/login"
        ),
    )


class TestExceptionHierarchy:
    """The new classes exist and inherit from the contract bases."""

    def test_boursedirect_error_is_connector_error(self):
        assert issubclass(BourseDirectError, ConnectorError)
        assert issubclass(BourseDirectError, Exception)

    def test_boursedirect_auth_error_is_boursedirect_and_contract_auth_error(self):
        assert issubclass(BourseDirectAuthError, BourseDirectError)
        assert issubclass(BourseDirectAuthError, AuthenticationError)

    def test_boursedirect_data_error_is_boursedirect_and_contract_data_error(self):
        assert issubclass(BourseDirectDataError, BourseDirectError)
        assert issubclass(BourseDirectDataError, ConnectorDataError)

    def test_boursedirect_state_error_is_boursedirect_error(self):
        assert issubclass(BourseDirectStateError, BourseDirectError)

    def test_session_persistence_error_is_boursedirect_error_not_runtime_error(self):
        assert issubclass(SessionPersistenceError, BourseDirectError)
        assert issubclass(SessionPersistenceError, ConnectorError)
        assert not issubclass(SessionPersistenceError, RuntimeError)

    def test_hierarchy_classes_are_not_plain_value_errors(self):
        # The new classes must not be ValueError subclasses; call sites
        # should stop raising bare ValueError.
        for cls in (
            BourseDirectError,
            BourseDirectAuthError,
            BourseDirectDataError,
            BourseDirectStateError,
            SessionPersistenceError,
        ):
            assert not issubclass(cls, ValueError)

    def test_exceptions_module_exports_all_classes(self):
        import boursedirect_api.exceptions as exceptions_module

        for name in (
            "BourseDirectError",
            "BourseDirectAuthError",
            "BourseDirectDataError",
            "BourseDirectStateError",
            "SessionPersistenceError",
        ):
            assert hasattr(exceptions_module, name)


class TestLoginRaisesTypedErrors:
    """login() failures raise the new typed exceptions."""

    @pytest.mark.asyncio
    async def test_login_unconfirmed_authentication_raises_auth_error(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"success": False})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(keyring, "set_password"):
                        with pytest.raises(
                            BourseDirectAuthError, match="did not confirm authentication"
                        ):
                            await client.login("user@test.com", "password")

        assert not client.authenticated

    @pytest.mark.asyncio
    async def test_login_unconfirmed_authentication_is_contract_authentication_error(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"success": False})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(keyring, "set_password"):
                        with pytest.raises(AuthenticationError):
                            await client.login("user@test.com", "password")

        assert not client.authenticated

    @pytest.mark.asyncio
    async def test_login_unconfirmed_authentication_is_still_a_connector_error(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"success": False})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(keyring, "set_password"):
                        with pytest.raises(ConnectorError):
                            await client.login("user@test.com", "password")


class TestLoginWith2FARaisesTypedErrors:
    """login_with_2fa() state misuse and failures raise typed exceptions."""

    @pytest.mark.asyncio
    async def test_missing_pending_challenge_raises_state_error(self):
        client = BourseDirectClient()

        with pytest.raises(
            BourseDirectStateError, match="No pending 2FA challenge"
        ):
            await client.login_with_2fa("user@test.com", "password", "123456")

    @pytest.mark.asyncio
    async def test_username_mismatch_raises_state_error(self):
        client = BourseDirectClient()
        client._two_factor_pending = True
        client._username = "user@test.com"

        with pytest.raises(
            BourseDirectStateError, match="2FA username must match the pending login"
        ):
            await client.login_with_2fa(
                "other@test.com", "password", "123456", method="totp"
            )

    @pytest.mark.asyncio
    async def test_unsupported_2fa_method_raises_state_error(self):
        client = BourseDirectClient()
        client._two_factor_pending = True
        client._username = "user@test.com"

        with pytest.raises(BourseDirectStateError, match="Unsupported 2FA method"):
            await client.login_with_2fa(
                "user@test.com", "password", "123456", method="carrier-pigeon"
            )

    @pytest.mark.asyncio
    async def test_unconfirmed_2fa_login_raises_auth_error(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        responses = [
            challenge_response(),
            mock_response({"success": True}),
            mock_response({"success": False}),
        ]

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, side_effect=responses
                ):
                    await client.login("user@test.com", "password")
                    with pytest.raises(
                        BourseDirectAuthError, match="did not confirm"
                    ):
                        await client.login_with_2fa(
                            "user@test.com", "password", "123456"
                        )

        assert not client.authenticated


class TestRestoreSessionRaisesTypedErrors:
    """restore_session() input and data failures raise typed exceptions."""

    @pytest.mark.asyncio
    async def test_empty_username_raises_state_error(self):
        client = BourseDirectClient()

        with pytest.raises(BourseDirectStateError, match="username must not be empty"):
            await client.restore_session("   ")

    @pytest.mark.asyncio
    async def test_invalid_stored_session_data_raises_data_error(self):
        client = BourseDirectClient()
        stored_cookie = json.dumps(
            [
                {
                    "name": "session",
                    "value": "sample-cookie-value",
                    "domain": "evilboursedirect.fr",
                    "path": "/",
                    "secure": True,
                    "expires": None,
                }
            ]
        )

        with patch.object(keyring, "get_password", return_value=stored_cookie):
            with pytest.raises(
                BourseDirectDataError, match="Stored session data is invalid"
            ):
                await client.restore_session("user@test.com")

        assert not client.authenticated


class TestSessionPersistenceErrorBehavior:
    """SessionPersistenceError keeps its name but joins the hierarchy."""

    @pytest.mark.asyncio
    async def test_missing_bdsession_cookie_raises_session_persistence_error(self):
        client = BourseDirectClient()
        client._username = "user@test.com"
        response = mock_response({"status": "ok"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with pytest.raises(SessionPersistenceError):
                        await client.login("user@test.com", "password")

    def test_session_persistence_error_is_catchable_as_connector_error(self):
        with pytest.raises(ConnectorError):
            raise SessionPersistenceError("sample failure")


class TestTwoFactorHelpersRaiseTypedErrors:
    """get_enabled_2fa_methods() raises typed exceptions, not ValueError."""

    def test_invalid_response_raises_data_error(self):
        with pytest.raises(
            BourseDirectDataError, match="invalid 2FA systems response"
        ):
            get_enabled_2fa_methods("not-a-mapping")

    def test_missing_systems_list_raises_data_error(self):
        with pytest.raises(
            BourseDirectDataError, match="invalid 2FA systems response"
        ):
            get_enabled_2fa_methods({"systems": "not-a-list"})

    def test_invalid_system_entry_raises_data_error(self):
        with pytest.raises(BourseDirectDataError, match="invalid 2FA system"):
            get_enabled_2fa_methods({"systems": ["not-a-mapping"]})

    def test_unsupported_enabled_method_raises_data_error(self):
        with pytest.raises(
            BourseDirectDataError, match="unsupported 2FA method"
        ):
            get_enabled_2fa_methods(
                {"systems": [{"type": "carrier-pigeon", "enabled": True}]}
            )

    def test_no_supported_method_enabled_raises_state_error(self):
        with pytest.raises(
            BourseDirectStateError, match="No supported 2FA method is enabled"
        ):
            get_enabled_2fa_methods(
                {"systems": [{"type": "totp", "enabled": False}]}
            )

    def test_supported_methods_still_returned(self):
        methods = get_enabled_2fa_methods(
            {
                "systems": [
                    {"type": "totp", "enabled": True},
                    {"type": "sms", "enabled": True},
                ]
            }
        )
        assert methods == ["totp", "sms"]