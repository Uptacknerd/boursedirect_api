"""Unit tests for BourseDirectClient."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import keyring
import keyring.errors
import pytest

from boursedirect_api.client import BourseDirectClient, Portfolio, Position
from boursedirect_api.exceptions import (
    BourseDirectAuthError,
    BourseDirectDataError,
    BourseDirectStateError,
    SessionPersistenceError,
)


def mock_response(data):
    response = MagicMock()
    response.json.return_value = data
    response.raise_for_status = MagicMock()
    return response


class TestClientInit:
    """Test client initialization."""

    def test_default_branding(self):
        client = BourseDirectClient()
        assert client.branding == "boursedirect"

    def test_custom_branding(self):
        client = BourseDirectClient(branding="ginkgo")
        assert client.branding == "ginkgo"

    def test_default_user_agent(self):
        client = BourseDirectClient()
        assert "Chrome" in client.session.headers["User-Agent"]

    def test_custom_user_agent(self):
        ua = "CustomBot/1.0"
        client = BourseDirectClient(user_agent=ua)
        assert client.session.headers["User-Agent"] == ua

    def test_not_authenticated_initially(self):
        client = BourseDirectClient()
        assert not client.authenticated


class TestLogin:
    """Test login endpoint."""

    @pytest.mark.asyncio
    async def test_login_success(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"status": "ok"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ) as mock_get:
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ) as mock_post:
                    with patch.object(keyring, "set_password"):
                        result = await client.login("user@test.com", "password123")

        assert result == {"status": "ok"}
        assert client.authenticated
        mock_post.assert_awaited_once()
        call_args = mock_post.call_args
        assert "/hub/auth/login" in call_args.args[0]
        assert call_args.kwargs["json"]["username"] == "user@test.com"
        assert call_args.kwargs["json"]["password"] == "password123"
        # The login page is fetched first to collect session cookies.
        assert "/fr/login" in mock_get.call_args.args[0]

    @pytest.mark.asyncio
    async def test_login_strips_username(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"status": "ok"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ) as mock_post:
                    with patch.object(keyring, "set_password"):
                        await client.login("  user@test.com  ", "pass")

        assert mock_post.call_args.kwargs["json"]["username"] == "user@test.com"

    @pytest.mark.asyncio
    async def test_login_with_2fa_challenge_does_not_authenticate_or_save_session(self):
        client = BourseDirectClient()
        response = mock_response(
            {"two_factor_required": True, "method": "totp"}
        )

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(keyring, "set_password") as set_password:
                        result = await client.login("user@test.com", "password")

        assert result["two_factor_required"]
        assert not client.authenticated
        set_password.assert_not_called()

    @pytest.mark.asyncio
    async def test_login_accepts_403_only_for_2fa_required_response(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "session", "sample-cookie-value", domain=".boursedirect.fr", path="/"
        )
        body = {"error": "2FA required", "redirect": None, "sensitive": False}
        response = httpx.Response(
            403,
            json=body,
            request=httpx.Request(
                "POST", "https://www.boursedirect.fr/hub/auth/login"
            ),
        )

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(keyring, "set_password") as set_password:
                        result = await client.login("user@test.com", "password")

        assert result == {**body, "two_factor_required": True}
        assert not client.authenticated
        set_password.assert_not_called()

    @pytest.mark.asyncio
    async def test_login_raises_for_non_2fa_403_response(self):
        client = BourseDirectClient()
        response = httpx.Response(
            403,
            json={"error": "Access denied"},
            request=httpx.Request(
                "POST", "https://www.boursedirect.fr/hub/auth/login"
            ),
        )

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with pytest.raises(httpx.HTTPStatusError, match="403"):
                        await client.login("user@test.com", "password")

    @pytest.mark.asyncio
    async def test_login_saves_session_cookies_without_password(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-cookie-value", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"status": "ok"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(keyring, "set_password") as set_password:
                        await client.login("user@test.com", "password123")

        set_password.assert_called_once()
        service, account, stored = set_password.call_args.args
        assert service == "boursedirect-api:boursedirect"
        assert account == "user@test.com"
        assert json.loads(stored) == [
            {
                "name": "BDSESSION",
                "value": "sample-cookie-value",
                "domain": ".boursedirect.fr",
                "path": "/",
                "secure": False,
                "expires": None,
            }
        ]
        assert "password123" not in stored

    @pytest.mark.asyncio
    async def test_login_does_not_authenticate_on_explicit_failure(self):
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
                    with patch.object(keyring, "set_password") as set_password:
                        with pytest.raises(BourseDirectAuthError, match="did not confirm authentication"):
                            await client.login("user@test.com", "password")

        assert not client.authenticated
        set_password.assert_not_called()

    @pytest.mark.asyncio
    async def test_login_fails_if_bdsession_cookie_cannot_be_saved(self):
        client = BourseDirectClient()
        response = mock_response({"status": "ok"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(keyring, "set_password") as set_password:
                        with pytest.raises(SessionPersistenceError, match="BDSESSION"):
                            await client.login("user@test.com", "password")

        assert not client.authenticated
        set_password.assert_not_called()

    @pytest.mark.asyncio
    async def test_login_reports_keyring_storage_failure(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"status": "ok"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, return_value=response
                ):
                    with patch.object(
                        keyring,
                        "set_password",
                        side_effect=keyring.errors.KeyringError("backend unavailable"),
                    ):
                        with pytest.raises(SessionPersistenceError, match="system keyring"):
                            await client.login("user@test.com", "password")

        assert not client.authenticated


class TestLoginWith2FA:
    """Test 2FA login flow."""

    @pytest.mark.asyncio
    async def test_get_2fa_active_systems(self):
        client = BourseDirectClient()
        response = mock_response(
            {
                "systems": [
                    {"type": "sms", "enabled": False},
                    {"type": "totp", "enabled": True},
                ]
            }
        )

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ) as mock_get:
                result = await client.get_2fa_active_systems()

        assert result == {
            "systems": [
                {"type": "sms", "enabled": False},
                {"type": "totp", "enabled": True},
            ]
        }
        assert mock_get.call_args.args[0].endswith(
            "/hub/auth/two-factor/login/active-systems/boursedirect"
        )

    @pytest.mark.asyncio
    async def test_login_with_2fa_validates_code_then_completes_login(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-cookie-value", domain=".boursedirect.fr", path="/"
        )
        challenge_response = httpx.Response(
            403,
            json={"error": "2FA required", "redirect": None, "sensitive": False},
            request=httpx.Request(
                "POST", "https://www.boursedirect.fr/hub/auth/login"
            ),
        )
        active_systems_response = mock_response(
            {"systems": [{"type": "totp", "enabled": True}]}
        )
        state_response = mock_response({"state": "ACTIVATED"})
        validation_response = mock_response({"success": True})
        login_response = mock_response(
            {"success": True, "redirect": "/fr/page/inventaire"}
        )

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "get",
                new_callable=AsyncMock,
                side_effect=[
                    mock_response(""),
                    active_systems_response,
                    state_response,
                ],
            ) as mock_get:
                with patch.object(
                    client.session,
                    "post",
                    new_callable=AsyncMock,
                    side_effect=[
                        challenge_response,
                        validation_response,
                        login_response,
                    ],
                ) as mock_post:
                    with patch.object(keyring, "set_password") as set_password:
                        challenge = await client.login(
                            "user@test.com", "password123"
                        )
                        systems = await client.get_2fa_active_systems()
                        state = await client.get_2fa_state()
                        result = await client.login_with_2fa(
                            "user@test.com",
                            "password123",
                            "123456",
                            method="totp",
                        )

        assert challenge["two_factor_required"]
        assert systems["systems"][0]["type"] == "totp"
        assert state["state"] == "ACTIVATED"
        assert result == {"success": True, "redirect": "/fr/page/inventaire"}
        assert [call.args[0].rsplit("/", 1)[-1] for call in mock_post.call_args_list] == [
            "login",
            "validate-totp",
            "login-2fa",
        ]
        assert mock_post.call_args_list[1].kwargs["json"] == {
            "code": "123456",
            "branding": "boursedirect",
            "trusted_device": False,
        }
        assert mock_post.call_args_list[2].kwargs["json"] == {
            "username": "user@test.com",
            "password": "password123",
            "branding": "boursedirect",
            "redirect": None,
        }
        assert mock_get.call_count == 3
        assert client.authenticated
        set_password.assert_called_once()
        saved_cookies = json.loads(set_password.call_args.args[2])
        assert any(cookie["name"] == "BDSESSION" for cookie in saved_cookies)

    @pytest.mark.asyncio
    async def test_login_with_sms_2fa_sends_and_validates_otp_before_final_login(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        challenge_response = httpx.Response(
            403,
            json={"error": "2FA required"},
            request=httpx.Request(
                "POST", "https://www.boursedirect.fr/hub/auth/login"
            ),
        )
        responses = [
            challenge_response,
            mock_response({"status": "sent"}),
            mock_response({"success": True}),
            mock_response({"success": True, "redirect": "/fr/page/inventaire"}),
        ]

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session, "post", new_callable=AsyncMock, side_effect=responses
                ) as mock_post:
                    await client.login("user@test.com", "password")
                    await client.generate_otp()
                    with patch.object(keyring, "set_password"):
                        result = await client.login_with_2fa(
                            "user@test.com", "password", "654321", method="sms"
                        )

        assert result["success"]
        assert [call.args[0].rsplit("/", 1)[-1] for call in mock_post.call_args_list] == [
            "login",
            "generate-and-send-otp",
            "validate-otp",
            "login-2fa",
        ]

    @pytest.mark.asyncio
    async def test_login_with_2fa_requires_pending_challenge(self):
        client = BourseDirectClient()

        with pytest.raises(BourseDirectStateError, match="No pending 2FA challenge"):
            await client.login_with_2fa("user@test.com", "password", "123456")

    @pytest.mark.asyncio
    async def test_login_with_2fa_requires_successful_final_response(self):
        client = BourseDirectClient()
        challenge_response = httpx.Response(
            403,
            json={"error": "2FA required"},
            request=httpx.Request(
                "POST", "https://www.boursedirect.fr/hub/auth/login"
            ),
        )
        responses = [
            challenge_response,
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
                    with pytest.raises(BourseDirectAuthError, match="did not confirm"):
                        await client.login_with_2fa(
                            "user@test.com", "password", "123456"
                        )

        assert not client.authenticated

    @pytest.mark.asyncio
    async def test_validate_totp(self):
        client = BourseDirectClient()
        response = mock_response({"status": "authenticated"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ) as mock_post:
                result = await client.validate_totp("123456")

        assert result == {"status": "authenticated"}
        assert not client.authenticated
        assert "/hub/auth/two-factor/validate-totp" in mock_post.call_args.args[0]
        assert mock_post.call_args.kwargs["json"]["code"] == "123456"

    @pytest.mark.asyncio
    async def test_validate_otp(self):
        client = BourseDirectClient()
        response = mock_response({"status": "authenticated"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ) as mock_post:
                result = await client.validate_otp("654321")

        assert result == {"status": "authenticated"}
        assert not client.authenticated
        assert "/hub/auth/two-factor/validate-otp" in mock_post.call_args.args[0]

    @pytest.mark.asyncio
    async def test_final_2fa_login_saves_session_cookies(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-cookie-value", domain=".boursedirect.fr", path="/"
        )
        challenge_response = httpx.Response(
            403,
            json={"error": "2FA required"},
            request=httpx.Request(
                "POST", "https://www.boursedirect.fr/hub/auth/login"
            ),
        )
        validation_response = mock_response({"success": True})
        login_response = mock_response({"success": True})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=mock_response("")
            ):
                with patch.object(
                    client.session,
                    "post",
                    new_callable=AsyncMock,
                    side_effect=[
                        challenge_response,
                        validation_response,
                        login_response,
                    ],
                ):
                    with patch.object(keyring, "set_password") as set_password:
                        await client.login("user@test.com", "password")
                        await client.login_with_2fa(
                            "user@test.com", "password", "123456"
                        )

        set_password.assert_called_once()


class TestSessionManagement:
    """Test session management."""

    @pytest.mark.asyncio
    async def test_restore_session_loads_cookies_from_keyring(self):
        client = BourseDirectClient()

        serialized_cookies = json.dumps(
            [
                {
                    "name": "BDSESSION",
                    "value": "sample-cookie-value",
                    "domain": ".boursedirect.fr",
                    "path": "/",
                    "secure": True,
                    "expires": None,
                }
            ]
        )
        with patch.object(
            keyring, "get_password", return_value=serialized_cookies
        ) as get_password:
            restored = await client.restore_session(" user@test.com ")

        assert restored
        assert client.authenticated
        get_password.assert_called_once_with("boursedirect-api:boursedirect", "user@test.com")
        cookie = next(
            cookie
            for cookie in client.session.cookies.jar
            if cookie.name == "BDSESSION"
        )
        assert cookie.value == "sample-cookie-value"
        assert cookie.secure
        assert client.session.cookies.get("branding") == "boursedirect"

    @pytest.mark.asyncio
    async def test_restore_session_returns_false_when_no_saved_session(self):
        client = BourseDirectClient()

        with patch.object(keyring, "get_password", return_value=None):
            restored = await client.restore_session("user@test.com")

        assert not restored
        assert not client.authenticated

    @pytest.mark.asyncio
    async def test_keyring_transformer_seals_and_unseals_values(self):
        client = BourseDirectClient()
        client.set_keyring_transformer(
            encrypt=lambda value: f"sealed:{value}",
            decrypt=lambda value: value.removeprefix("sealed:"),
        )

        serialized_cookies = json.dumps(
            [
                {
                    "name": "BDSESSION",
                    "value": "sample-cookie-value",
                    "domain": ".boursedirect.fr",
                    "path": "/",
                    "secure": True,
                    "expires": None,
                }
            ]
        )
        with patch.object(
            keyring, "get_password", return_value=f"sealed:{serialized_cookies}"
        ):
            restored = await client.restore_session("user@test.com")

        assert restored
        cookie = next(
            cookie
            for cookie in client.session.cookies.jar
            if cookie.name == "BDSESSION"
        )
        assert cookie.value == "sample-cookie-value"

    @pytest.mark.asyncio
    async def test_save_session_uses_keyring_transformer(self):
        client = BourseDirectClient()
        client._username = "user@test.com"
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        client.set_keyring_transformer(
            encrypt=lambda value: f"sealed:{value}",
            decrypt=lambda value: value.removeprefix("sealed:"),
        )

        with patch.object(keyring, "set_password") as set_password:
            await client._save_session()

        stored = set_password.call_args.args[2]
        assert stored.startswith("sealed:")
        # The transformer received the serialized cookies and wrapped them.
        assert json.loads(stored.removeprefix("sealed:"))[0]["name"] == "BDSESSION"

    @pytest.mark.asyncio
    async def test_restore_session_rejects_untrusted_cookie_domain(self):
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
            with pytest.raises(BourseDirectDataError, match="Stored session data is invalid"):
                await client.restore_session("user@test.com")

        assert not client.authenticated

    @pytest.mark.asyncio
    async def test_logout_clears_cookies(self):
        client = BourseDirectClient()
        client.session.cookies.set("test", "value")
        client._username = "user@test.com"
        client._authenticated = True

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "post",
                new_callable=AsyncMock,
                return_value=mock_response({}),
            ):
                with patch.object(keyring, "get_password", return_value="stored"):
                    with patch.object(keyring, "delete_password") as delete_password:
                        await client.logout()

        assert not client.authenticated
        assert len(client.session.cookies) == 0
        delete_password.assert_called_once_with(
            "boursedirect-api:boursedirect", "user@test.com"
        )

    @pytest.mark.asyncio
    async def test_logout_surfaces_request_error_and_clears_local_session(self):
        client = BourseDirectClient()
        client.session.cookies.set("test", "value")
        client._authenticated = True

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "post",
                new_callable=AsyncMock,
                side_effect=httpx.ConnectError("connection failed"),
            ):
                with pytest.raises(httpx.ConnectError):
                    await client.logout()

        assert not client.authenticated
        assert len(client.session.cookies) == 0

    @pytest.mark.asyncio
    async def test_get_sessions(self):
        client = BourseDirectClient()
        response = mock_response({"sessions": []})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ) as mock_get:
                result = await client.get_sessions()

        assert result == {"sessions": []}
        assert "/hub/auth/sessions" in mock_get.call_args.args[0]

    @pytest.mark.asyncio
    async def test_context_manager_closes_client(self):
        client = BourseDirectClient()

        with patch.object(client.session, "aclose", new_callable=AsyncMock) as close:
            async with client:
                pass

        close.assert_awaited_once()


class TestAdditionalEndpoints:
    """Test remaining async endpoint methods."""

    @pytest.mark.asyncio
    async def test_generate_otp_state_verify_and_delete_session(self):
        client = BourseDirectClient()
        post_responses = [
            mock_response({"status": "sent"}),
            mock_response({"valid": True}),
        ]
        state_response = mock_response({"enabled": True})
        delete_response = mock_response({"status": "deleted"})

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "post",
                new_callable=AsyncMock,
                side_effect=post_responses,
            ) as mock_post:
                with patch.object(
                    client.session,
                    "get",
                    new_callable=AsyncMock,
                    return_value=state_response,
                ) as mock_get:
                    with patch.object(
                        client.session,
                        "delete",
                        new_callable=AsyncMock,
                        return_value=delete_response,
                    ) as mock_delete:
                        assert await client.generate_otp() == {"status": "sent"}
                        assert await client.verify_session() == {"valid": True}
                        assert await client.get_2fa_state() == {"enabled": True}
                        assert await client.delete_session("session-id") == {
                            "status": "deleted"
                        }

        assert "/two-factor/generate-and-send-otp" in mock_post.call_args_list[0].args[0]
        assert "/verify" in mock_post.call_args_list[1].args[0]
        assert "/two-factor/login/state/boursedirect" in mock_get.call_args.args[0]
        assert "/session/session-id" in mock_delete.call_args.args[0]


class TestFullLoginFlow:
    """Test complete login flow with 2FA."""

    @pytest.mark.asyncio
    async def test_complete_2fa_flow(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", "sample-session-cookie", domain=".boursedirect.fr", path="/"
        )
        mock_step1 = httpx.Response(
            403,
            json={"error": "2FA required"},
            request=httpx.Request(
                "POST", "https://www.boursedirect.fr/hub/auth/login"
            ),
        )
        mock_step2 = mock_response({"success": True})
        mock_step3 = mock_response(
            {"success": True, "redirect": "/fr/page/inventaire"}
        )

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "get",
                new_callable=AsyncMock,
                side_effect=[
                    mock_response(""),
                    mock_response({"systems": [{"type": "totp", "enabled": True}]}),
                    mock_response({"state": "ACTIVATED"}),
                ],
            ):
                with patch.object(
                    client.session,
                    "post",
                    new_callable=AsyncMock,
                    side_effect=[mock_step1, mock_step2, mock_step3],
                ):
                    with patch.object(keyring, "set_password"):
                        challenge = await client.login("user@test.com", "password")
                        systems = await client.get_2fa_active_systems()
                        state = await client.get_2fa_state()
                        result = await client.login_with_2fa(
                            "user@test.com", "password", "123456", method="totp"
                        )

        assert challenge["two_factor_required"]
        assert systems["systems"][0]["enabled"]
        assert state["state"] == "ACTIVATED"
        assert result["success"]
        assert client.authenticated


class TestListPortfolios:
    """Test portfolio listing over the Socket.IO service."""

    _authorized_packet = "42" + json.dumps(
        [
            "authorized",
            {
                "portfolios": [
                    {
                        "id": "508TI00000000000EUR",
                        "type": "PEA",
                        "label": "MR DUPONT Jean",
                    },
                    {
                        "id": "508TI00000000001EUR",
                        "type": "CTO",
                        "label": "MME DUPONT Marie",
                    },
                ]
            },
        ]
    )

    @staticmethod
    def _fake_socket(packets):
        """Build a fake WebSocket yielding *packets* and recording sends."""
        sent: list[str] = []

        class FakeSocket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def _iter(self):
                for packet in packets:
                    yield packet

            def __aiter__(self):
                return self._iter()

            async def send(self, message):
                sent.append(message)

        return FakeSocket(), sent

    @pytest.mark.asyncio
    async def test_list_portfolios_parses_authorized_event(self):
        client = BourseDirectClient()
        socket, sent = self._fake_socket(
            ["0", "40{}", self._authorized_packet]
        )

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            portfolios = await client.list_portfolios()

        assert len(portfolios) == 2
        assert portfolios[0].id == "508TI00000000000EUR"
        assert portfolios[0].account_type == "PEA"
        assert portfolios[0].label == "MR DUPONT Jean"
        assert portfolios[1].id == "508TI00000000001EUR"
        assert portfolios[1].account_type == "CTO"
        # Engine.IO open packet triggers the namespace connect.
        assert "40" in sent

    @pytest.mark.asyncio
    async def test_list_portfolios_empty_accounts(self):
        client = BourseDirectClient()
        packet = "42" + json.dumps(["authorized", {"portfolios": []}])
        socket, _ = self._fake_socket(["0", packet])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            portfolios = await client.list_portfolios()

        assert portfolios == []

    @pytest.mark.asyncio
    async def test_list_portfolios_raises_on_error_event(self):
        client = BourseDirectClient()
        packet = "42" + json.dumps(["error", "unauthorized"])
        socket, _ = self._fake_socket(["0", packet])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            with pytest.raises(BourseDirectDataError):
                await client.list_portfolios()

    @pytest.mark.asyncio
    async def test_list_portfolios_raises_on_invalid_payload(self):
        client = BourseDirectClient()
        packet = "42" + json.dumps(["authorized", {"portfolios": "not-a-list"}])
        socket, _ = self._fake_socket(["0", packet])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            with pytest.raises(BourseDirectDataError):
                await client.list_portfolios()

    @pytest.mark.asyncio
    async def test_list_portfolios_raises_when_socket_closes(self):
        client = BourseDirectClient()
        socket, _ = self._fake_socket(["0"])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            with pytest.raises(BourseDirectDataError):
                await client.list_portfolios()

    @pytest.mark.asyncio
    async def test_portfolio_dataclass(self):
        p = Portfolio(
            id="508TI00000000000EUR",
            account_type="PEA",
            label="MR DUPONT Jean",
            asset_count=20,
        )
        assert p.id == "508TI00000000000EUR"
        assert p.account_type == "PEA"
        assert p.label == "MR DUPONT Jean"
        assert p.asset_count == 20


class TestListPositions:
    """Test WebSocket-backed position listing (position.snapshot events)."""

    _position_payload = {
        "type": "cash",
        "portfolio": "508TI00083376340EUR",
        "share": {
            "isin": "FR0014004L86",
            "name": "Dassault Aviation",
            "close": "351.600000000",
            "last": "362.600000000",
            "variation": 3.13,
            "type": "stock",
            "slug": "dassault-aviation-FR0014004L86-AM-EUR-XPAR",
            "mic": "XPAR",
            "market": {"mic": "XPAR", "name": "EURONEXT PARIS", "country": "FR"},
            "sector": "Aéronautique Espace Armement",
            "ticker": "AM",
            "currency": "EUR",
            "side": None,
            "parity": None,
            "portion": 1,
            "expression": "currency",
            "expiry_date": None,
            "nominal_amount": 0.8,
            "sinara": {"symbol": "E:AM", "exchange": "PAR"},
            "change": 1,
        },
        "quantity": {"number": 1, "decimals": 2},
        "average_price": {"number": 288.85, "decimals": 3},
        "average_variation": 25.53,
        "valuation": "362.60",
        "forecast": "73.75",
        "weight": "6.07",
        "benchmark": "25.53",
        "key": "FR0014004L86-XPAR-EUR-cash",
        "ownership": "holder",
    }

    @staticmethod
    def _fake_socket(packets):
        """Build a fake WebSocket yielding *packets* and recording sends."""
        sent: list[str] = []

        class FakeSocket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def _iter(self):
                for packet in packets:
                    yield packet

            def __aiter__(self):
                return self._iter()

            async def send(self, message):
                sent.append(message)

        return FakeSocket(), sent

    @staticmethod
    def _event(name, payload):
        return "42" + json.dumps([name, payload])

    @pytest.mark.asyncio
    async def test_list_positions_parses_snapshot(self):
        client = BourseDirectClient()
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("position.snapshot", self._position_payload)
        socket, sent = self._fake_socket(["0", "40{}", authorized, snapshot, "2"])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            positions = await client.list_positions(
                "508TI00083376340EUR", settle_seconds=0.0, max_seconds=5
            )

        assert len(positions) == 1
        pos = positions[0]
        assert pos.name == "Dassault Aviation"
        assert pos.ticker == "AM"
        assert pos.market == "XPAR"
        assert pos.currency == "EUR"
        assert pos.quantity == 1.0
        assert pos.current_price == 362.6
        assert pos.valuation == 362.6
        assert pos.pru == 288.85
        assert pos.gain_loss == 73.75
        assert pos.gain_loss_percent == 25.53
        assert pos.weight == 6.07
        # New contract fields.
        assert pos.isin == "FR0014004L86"
        assert pos.portfolio == "508TI00083376340EUR"
        assert pos.instrument_id == "FR0014004L86-XPAR-EUR-cash"
        assert pos.ownership == "holder"
        # subscribe.all emitted right after authorization.
        assert any(
            message.startswith("42") and "subscribe.all" in message for message in sent
        )

    @pytest.mark.asyncio
    async def test_list_positions_upserts_updates_by_key(self):
        client = BourseDirectClient()
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("position.snapshot", self._position_payload)
        updated = self._event(
            "position.update",
            dict(self._position_payload, valuation="400.00", weight="7.00"),
        )
        socket, _ = self._fake_socket(["0", authorized, snapshot, updated])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            positions = await client.list_positions(
                "508TI00083376340EUR", settle_seconds=0.0, max_seconds=5
            )

        assert len(positions) == 1
        assert positions[0].valuation == 400.0
        assert positions[0].weight == 7.0

    @pytest.mark.asyncio
    async def test_list_positions_handles_destroy(self):
        client = BourseDirectClient()
        other = dict(
            self._position_payload,
            key="OTHER-key",
            share=dict(self._position_payload["share"], ticker="EN"),
        )
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("position.snapshot", self._position_payload)
        snapshot2 = self._event("position.snapshot", other)
        destroy = self._event(
            "position.destroy", {"key": self._position_payload["key"]}
        )
        socket, _ = self._fake_socket(
            ["0", authorized, snapshot, snapshot2, destroy, "2"]
        )

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            positions = await client.list_positions(
                "508TI00083376340EUR", settle_seconds=0.0, max_seconds=5
            )

        assert len(positions) == 1
        assert positions[0].ticker == "EN"

    @pytest.mark.asyncio
    async def test_list_positions_ignores_demo_account(self):
        client = BourseDirectClient()
        demo = dict(self._position_payload, portfolio="508TI980DEMOEUR")
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("position.snapshot", demo)
        socket, _ = self._fake_socket(["0", authorized, snapshot])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            positions = await client.list_positions(
                "508TI00083376340EUR", settle_seconds=0.0, max_seconds=5
            )

        assert positions == []

    @pytest.mark.asyncio
    async def test_list_positions_stops_after_silence(self):
        client = BourseDirectClient()
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("position.snapshot", self._position_payload)
        # A second snapshot after the settle window would be ignored.
        socket, _ = self._fake_socket(["0", authorized, snapshot, snapshot])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            positions = await client.list_positions(
                "508TI00083376340EUR", settle_seconds=0.0, max_seconds=5
            )

        # settle_seconds=0 stops right after the first event.
        assert len(positions) == 1

    @pytest.mark.asyncio
    async def test_list_positions_raises_when_closed_without_authorization(self):
        client = BourseDirectClient()
        socket, _ = self._fake_socket(["0"])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            with pytest.raises(BourseDirectDataError):
                await client.list_positions(
                    "508TI00083376340EUR", settle_seconds=0.0, max_seconds=5
                )

    @pytest.mark.asyncio
    async def test_stream_positions_yields_events(self):
        client = BourseDirectClient()
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("position.snapshot", self._position_payload)
        socket, _ = self._fake_socket(["0", authorized, snapshot, "2"])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            positions = [
                pos
                async for pos in client.stream_positions(
                    "508TI00083376340EUR", settle_seconds=0.0, max_seconds=5
                )
            ]

        assert len(positions) == 1
        assert positions[0].isin == "FR0014004L86"

    def test_position_dataclass(self):
        p = Position(
            name="AXA",
            ticker="CS",
            market="XPAR",
            currency="EUR",
            quantity=8,
            current_price=47.0,
            valuation=376.0,
            pru=18.9807,
            gain_loss=224.15,
            gain_loss_percent=147.62,
            weight=5.0,
        )
        assert p.name == "AXA"
        assert p.ticker == "CS"
        assert p.quantity == 8
        assert p.valuation == 376.0
        # New optional fields default to None.
        assert p.isin is None
        assert p.portfolio is None
        assert p.instrument_id is None
        assert p.ownership is None


class TestGetBalance:
    """Test the balance.snapshot/balance.update WebSocket parser."""

    _balance_payload = {
        "portfolio": "508TI00085580824EUR",
        "date": {
            "current": "21/12",
            "current_date": "2026-12-21T17:03:02.537+01:00",
            "last": "18/12",
            "last_date": "2026-12-18T00:00:00.000+01:00",
        },
        "cash_valuation": {"current": 1832.26, "last": 1832.26, "variation": 0},
        "portfolio_valuation": {"current": 0, "last": 0, "variation": 0},
        "gain_or_loss": {"srd": {"current": 0, "last": 0, "variation": 0}},
        "liquidation": {"current": 0, "last": 0, "variation": 0},
        "buying_power": {"cash": 1832.26, "srd": 0},
        "total": {"current": 1832.26, "last": 1832.26, "variation": 0},
    }

    @staticmethod
    def _fake_socket(packets):
        sent: list[str] = []

        class FakeSocket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def _iter(self):
                for packet in packets:
                    yield packet

            def __aiter__(self):
                return self._iter()

            async def send(self, message):
                sent.append(message)

        return FakeSocket(), sent

    @staticmethod
    def _event(name, payload):
        return "42" + json.dumps([name, payload])

    @pytest.mark.asyncio
    async def test_get_balance_parses_snapshot(self):
        client = BourseDirectClient()
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("balance.snapshot", self._balance_payload)
        socket, sent = self._fake_socket(["0", "40{}", authorized, snapshot, "2"])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            balance = await client.get_balance(
                "508TI00085580824EUR", settle_seconds=0.0, max_seconds=5
            )

        assert balance is not None
        assert balance.portfolio == "508TI00085580824EUR"
        assert balance.cash_valuation == 1832.26
        assert balance.portfolio_valuation == 0.0
        assert balance.total == 1832.26
        assert balance.buying_power_cash == 1832.26
        assert balance.date_current == "21/12"
        assert balance.date_last == "18/12"
        assert any(
            message.startswith("42") and "subscribe.all" in message for message in sent
        )

    @pytest.mark.asyncio
    async def test_get_balance_last_update_wins(self):
        client = BourseDirectClient()
        authorized = self._event("authorized", {"portfolios": []})
        snapshot = self._event("balance.snapshot", self._balance_payload)
        updated = self._event(
            "balance.update",
            dict(
                self._balance_payload,
                cash_valuation={"current": 2000.0, "last": 1832.26, "variation": 0},
                total={"current": 2000.0, "last": 1832.26, "variation": 0},
            ),
        )
        socket, _ = self._fake_socket(["0", authorized, snapshot, updated])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            balance = await client.get_balance(
                "508TI00085580824EUR", settle_seconds=0.0, max_seconds=5
            )

        assert balance.cash_valuation == 2000.0
        assert balance.total == 2000.0

    @pytest.mark.asyncio
    async def test_get_balance_returns_none_when_no_event(self):
        client = BourseDirectClient()
        authorized = self._event("authorized", {"portfolios": []})
        socket, _ = self._fake_socket(["0", authorized])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            balance = await client.get_balance(
                "508TI00085580824EUR", settle_seconds=0.0, max_seconds=5
            )

        assert balance is None

    @pytest.mark.asyncio
    async def test_get_balance_raises_when_closed_without_authorization(self):
        client = BourseDirectClient()
        socket, _ = self._fake_socket(["0"])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            with pytest.raises(BourseDirectDataError):
                await client.get_balance(
                    "508TI00085580824EUR", settle_seconds=0.0, max_seconds=5
                )

    def test_balance_dataclass(self):
        from boursedirect_api.client import Balance

        b = Balance(
            portfolio="508TI00085580824EUR",
            cash_valuation=1832.26,
            portfolio_valuation=0.0,
            total=1832.26,
            buying_power_cash=1832.26,
            buying_power_srd=0.0,
            date_current="21/12",
            date_last="18/12",
        )
        assert b.portfolio == "508TI00085580824EUR"
        assert b.cash_valuation == 1832.26
        assert b.total == 1832.26



class TestCapabilities:
    """Test the connectors_contract capabilities descriptor."""

    def test_broker_identifier(self):
        client = BourseDirectClient()
        assert client.broker == "boursedirect"

    def test_capabilities_descriptor(self):
        from connectors_contract import Capabilities, TwoFactorMethod

        client = BourseDirectClient()
        caps = client.capabilities
        assert isinstance(caps, Capabilities)
        assert caps.two_factor is True
        assert TwoFactorMethod.TOTP in caps.two_factor_methods
        assert TwoFactorMethod.SMS in caps.two_factor_methods
        assert TwoFactorMethod.EMAIL in caps.two_factor_methods
        assert caps.session_persistence is True
        assert caps.multiple_accounts is True
        assert caps.positions is True
        # Delivered by the portfolio Socket.IO service (order.snapshot events).
        assert caps.transactions is True
        # Both sync modes are achievable: BD pushes the full history and
        # incremental filtering is done client-side by trade date.
        assert caps.transaction_sync_modes == ("full", "incremental")
        # Not yet verified against a stable endpoint (see TODO.md).
        assert caps.cash is False
        assert caps.portfolio_value_history is False

    def test_capabilities_frozen(self):
        client = BourseDirectClient()
        caps = client.capabilities
        with pytest.raises(Exception):
            caps.positions = False  # type: ignore[misc]


class TestParseOrder:
    """Test conversion of order.snapshot/order.update payloads."""

    _sample_payload = {
        "uuid": "order-uuid-1",
        "portfolio": "508TI00000000000EUR",
        "side": "buy",
        "type": "limit",
        "status": "market.filled",
        "share": {
            "isin": "FR0000120073",
            "name": "GROUPE CREDIT AGRICOLE",
            "ticker": "AC",
            "currency": "EUR",
            "mic": "XPAR",
            "market": {"mic": "XPAR", "name": "Euronext Paris"},
        },
        "quantity": {"ask": 10, "left": 0, "trade": 10},
        "price": {"limit": 42.5, "stop": None},
        "execution_price": 42.4,
        "settlement": "cash",
        "creation_date": "2024-01-15T09:00:00",
        "validity_date": "2024-01-16T17:30:00",
        "execution_date": "2024-01-15T09:05:00",
        "trades": [
            {
                "date": "2024-01-15T09:05:00",
                "quantity": "10",
                "price": 42.4,
                "avg_price": 42.4,
                "market": {"mic": "XPAR", "name": "Euronext Paris"},
            }
        ],
        "fees": {"amount": {"total": 4.2}},
        "FCEPlusMinusValue": None,
        "nature": "simple",
        "is_cancellable": False,
    }

    def test_parse_full_payload(self):
        from boursedirect_api.client import Order, Trade

        order = BourseDirectClient._parse_order(self._sample_payload)
        assert isinstance(order, Order)
        assert order.uuid == "order-uuid-1"
        assert order.portfolio == "508TI00000000000EUR"
        assert order.side == "buy"
        assert order.order_type == "limit"
        assert order.status == "market.filled"
        assert order.isin == "FR0000120073"
        assert order.ticker == "AC"
        assert order.currency == "EUR"
        assert order.mic == "XPAR"
        assert order.quantity_asked == 10
        assert order.quantity_left == 0
        assert order.quantity_traded == 10
        assert order.limit_price == 42.5
        assert order.execution_price == 42.4
        assert order.settlement == "cash"
        assert order.fees_total == 4.2
        assert order.nature == "simple"
        assert order.raw is self._sample_payload
        assert len(order.trades) == 1
        trade = order.trades[0]
        assert isinstance(trade, Trade)
        assert trade.quantity == 10.0
        assert trade.price == 42.4
        assert trade.market_mic == "XPAR"

    def test_parse_skips_demo_account(self):
        payload = dict(self._sample_payload, portfolio="508TI980DEMOEUR")
        assert BourseDirectClient._parse_order(payload) is None

    def test_parse_requires_uuid_and_portfolio(self):
        assert BourseDirectClient._parse_order({"uuid": "x"}) is None
        assert BourseDirectClient._parse_order({"portfolio": "y"}) is None
        assert BourseDirectClient._parse_order({}) is None

    def test_parse_tolerates_missing_sections(self):
        order = BourseDirectClient._parse_order(
            {"uuid": "u", "portfolio": "p"}
        )
        assert order is not None
        assert order.trades == []
        assert order.fees_total is None
        assert order.quantity_asked is None
        assert order.limit_price is None


class TestStreamOrders:
    """Test the order streaming generator over the Socket.IO service."""

    _order_payload = {
        "uuid": "order-uuid-1",
        "portfolio": "508TI00000000000EUR",
        "side": "sell",
        "type": "market",
        "status": "market.filled",
        "share": {"isin": "FR0000120073", "name": "AC", "ticker": "AC", "currency": "EUR"},
        "quantity": {"ask": 5, "left": 0, "trade": 5},
        "trades": [
            {"date": "2024-02-01T10:00:00", "quantity": 5, "price": 43.0}
        ],
    }

    @staticmethod
    def _fake_socket(packets):
        sent: list[str] = []

        class FakeSocket:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def _iter(self):
                for packet in packets:
                    yield packet

            def __aiter__(self):
                return self._iter()

            async def send(self, message):
                sent.append(message)

        return FakeSocket(), sent

    @pytest.mark.asyncio
    async def test_stream_orders_yields_parsed_orders(self):
        client = BourseDirectClient()
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        snapshot = "42" + json.dumps(["order.snapshot", self._order_payload])
        socket, sent = self._fake_socket(
            ["0", "40{}", authorized, snapshot, "2"]
        )

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = [
                order
                async for order in client.stream_orders(
                    "508TI00000000000EUR", settle_seconds=0.0, max_seconds=5
                )
            ]

        assert len(orders) == 1
        assert orders[0].uuid == "order-uuid-1"
        assert orders[0].side == "sell"
        # subscribe.all emitted right after authorization.
        assert any(
            message.startswith("42") and "subscribe.all" in message for message in sent
        )

    @pytest.mark.asyncio
    async def test_stream_orders_skips_demo_account(self):
        client = BourseDirectClient()
        demo_payload = dict(self._order_payload, portfolio="508TI980DEMOEUR")
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        snapshot = "42" + json.dumps(["order.snapshot", demo_payload])
        socket, _ = self._fake_socket(["0", authorized, snapshot])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = [
                order
                async for order in client.stream_orders(
                    "508TI00000000000EUR", settle_seconds=0.0, max_seconds=5
                )
            ]

        assert orders == []

    @pytest.mark.asyncio
    async def test_stream_orders_raises_on_error_event(self):
        client = BourseDirectClient()
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        error = "42" + json.dumps(["error", "boom"])
        socket, _ = self._fake_socket(["0", authorized, error])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            with pytest.raises(BourseDirectDataError):
                async for _ in client.stream_orders(
                    "508TI00000000000EUR", settle_seconds=0.0, max_seconds=5
                ):
                    pass

    @pytest.mark.asyncio
    async def test_list_transactions_upserts_by_uuid(self):
        client = BourseDirectClient()
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        snapshot = "42" + json.dumps(["order.snapshot", self._order_payload])
        updated = "42" + json.dumps(
            [
                "order.update",
                dict(self._order_payload, status="market.cancel"),
            ]
        )
        socket, _ = self._fake_socket(["0", authorized, snapshot, updated])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = await client.list_transactions(
                "508TI00000000000EUR", settle_seconds=0.0, max_seconds=5
            )

        assert len(orders) == 1
        assert orders[0].uuid == "order-uuid-1"
        # Last event wins.
        assert orders[0].status == "market.cancel"

    @pytest.mark.asyncio
    async def test_list_transactions_filters_trades_by_date_window(self):
        import datetime

        client = BourseDirectClient()
        payload = dict(
            self._order_payload,
            trades=[
                {"date": "2024-01-15T09:05:00", "quantity": 5, "price": 42.0},
                {"date": "2024-02-01T10:00:00", "quantity": 5, "price": 43.0},
                {"date": "2024-03-10T11:00:00", "quantity": 5, "price": 44.0},
            ],
        )
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        snapshot = "42" + json.dumps(["order.snapshot", payload])
        socket, _ = self._fake_socket(["0", authorized, snapshot])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = await client.list_transactions(
                "508TI00000000000EUR",
                settle_seconds=0.0,
                max_seconds=5,
                from_date=datetime.date(2024, 1, 1),
                to_date="2024-02-29",
            )

        assert len(orders) == 1
        # Trades outside the window are trimmed from the returned order.
        assert [trade.date for trade in orders[0].trades] == [
            "2024-01-15T09:05:00",
            "2024-02-01T10:00:00",
        ]

    @pytest.mark.asyncio
    async def test_list_transactions_excludes_orders_without_trade_in_window(self):
        import datetime

        client = BourseDirectClient()
        in_window = dict(
            self._order_payload,
            uuid="order-in",
            trades=[{"date": "2024-02-01T10:00:00", "quantity": 5, "price": 43.0}],
        )
        out_of_window = dict(
            self._order_payload,
            uuid="order-out",
            trades=[{"date": "2023-06-01T10:00:00", "quantity": 5, "price": 40.0}],
        )
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        packets = [
            "0",
            authorized,
            "42" + json.dumps(["order.snapshot", in_window]),
            "42" + json.dumps(["order.snapshot", out_of_window]),
        ]
        socket, _ = self._fake_socket(packets)

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = await client.list_transactions(
                "508TI00000000000EUR",
                settle_seconds=0.0,
                max_seconds=5,
                from_date=datetime.date(2024, 1, 1),
            )

        assert [order.uuid for order in orders] == ["order-in"]

    @pytest.mark.asyncio
    async def test_list_transactions_excludes_tradeless_orders_when_filtering(self):
        import datetime

        client = BourseDirectClient()
        tradeless = dict(self._order_payload, uuid="order-no-trades", trades=[])
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        packets = [
            "0",
            authorized,
            "42" + json.dumps(["order.snapshot", tradeless]),
        ]
        socket, _ = self._fake_socket(packets)

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = await client.list_transactions(
                "508TI00000000000EUR",
                settle_seconds=0.0,
                max_seconds=5,
                from_date=datetime.date(2024, 1, 1),
            )
        assert orders == []

        # Without any filter, trade-less orders are kept (backward compat).
        socket, _ = self._fake_socket(packets)
        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = await client.list_transactions(
                "508TI00000000000EUR", settle_seconds=0.0, max_seconds=5
            )
        assert [order.uuid for order in orders] == ["order-no-trades"]

    @pytest.mark.asyncio
    async def test_list_transactions_skips_unparseable_trade_dates(self):
        import datetime

        client = BourseDirectClient()
        payload = dict(
            self._order_payload,
            trades=[
                {"date": "not-a-date", "quantity": 5, "price": 42.0},
                {"date": "", "quantity": 5, "price": 42.5},
                {"date": "2024-02-01T10:00:00", "quantity": 5, "price": 43.0},
            ],
        )
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        snapshot = "42" + json.dumps(["order.snapshot", payload])
        socket, _ = self._fake_socket(["0", authorized, snapshot])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = await client.list_transactions(
                "508TI00000000000EUR",
                settle_seconds=0.0,
                max_seconds=5,
                from_date=datetime.date(2024, 1, 1),
            )

        assert len(orders) == 1
        assert [trade.date for trade in orders[0].trades] == ["2024-02-01T10:00:00"]

    @pytest.mark.asyncio
    async def test_list_transactions_excludes_order_when_all_dates_unparseable(self):
        import datetime

        client = BourseDirectClient()
        payload = dict(
            self._order_payload,
            trades=[
                {"date": "not-a-date", "quantity": 5, "price": 42.0},
                {"date": "", "quantity": 5, "price": 42.5},
            ],
        )
        authorized = "42" + json.dumps(["authorized", {"portfolios": []}])
        snapshot = "42" + json.dumps(["order.snapshot", payload])
        socket, _ = self._fake_socket(["0", authorized, snapshot])

        with patch("boursedirect_api.portfolio.connect") as mock_connect:
            mock_connect.return_value = socket
            orders = await client.list_transactions(
                "508TI00000000000EUR",
                settle_seconds=0.0,
                max_seconds=5,
                from_date=datetime.date(2024, 1, 1),
            )

        assert orders == []


class TestSecretRedactionInLogs:
    """The BDSESSION cookie value must never appear in log output.

    The connector currently emits no logging at all; this test locks that
    property in so future logging additions cannot leak the session token.
    """

    COOKIE_VALUE = "sample-session-cookie"

    @pytest.mark.asyncio
    async def test_bdsession_cookie_not_logged_after_login(self, caplog):
        import logging

        client = BourseDirectClient()
        client.session.cookies.set(
            "BDSESSION", self.COOKIE_VALUE, domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"status": "ok"})

        with caplog.at_level(logging.DEBUG, logger="boursedirect_api"):
            with patch("asyncio.sleep", new_callable=AsyncMock):
                with patch.object(
                    client.session,
                    "get",
                    new_callable=AsyncMock,
                    return_value=mock_response(""),
                ):
                    with patch.object(
                        client.session,
                        "post",
                        new_callable=AsyncMock,
                        return_value=response,
                    ):
                        with patch.object(keyring, "set_password"):
                            await client.login("user@test.com", "password123")

        assert client.authenticated
        assert self.COOKIE_VALUE not in caplog.text
