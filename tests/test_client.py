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
    """Test portfolio listing endpoint."""

    _sample_html = """
    <div id="cards-container">
      <div class="AccountCardSelector-module_card_Zt5-8 card"
           data-card="0"
           data-id="508TI00000000000EUR"
           data-testid="card-0">
        <span class="AccountCardSelector-module_assetNb_dr-TI">20 actifs</span>
        <span class="AccountCardSelector-module_accountType_4Vqxw"
              data-testid="card-type-0">PEA</span>
        <span class="AccountCardSelector-module_numbers_SY8Ef card-numbers"
              data-testid="card-numbers-0">508TI00000000000EUR</span>
        <span class="AccountCardSelector-module_accountLabel_n7GNk"
              data-testid="card-label-0">MR DUPONT Jean</span>
      </div>
      <div class="AccountCardSelector-module_card_Zt5-8 card"
           data-card="1"
           data-id="508TI00000000001EUR"
           data-testid="card-1">
        <span class="AccountCardSelector-module_assetNb_dr-TI">0 actifs</span>
        <span class="AccountCardSelector-module_accountType_4Vqxw"
              data-testid="card-type-1">CTO</span>
        <span class="AccountCardSelector-module_numbers_SY8Ef card-numbers"
              data-testid="card-numbers-1">508TI00000000001EUR</span>
        <span class="AccountCardSelector-module_accountLabel_n7GNk"
              data-testid="card-label-1">MR DUPONT Jean</span>
      </div>
    </div>
    """

    @pytest.mark.asyncio
    async def test_list_portfolios_parses_cards(self):
        client = BourseDirectClient()
        response = MagicMock()
        response.text = self._sample_html
        response.raise_for_status = MagicMock()

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ) as mock_get:
                portfolios = await client.list_portfolios()

        assert len(portfolios) == 2
        assert portfolios[0].id == "508TI00000000000EUR"
        assert portfolios[0].account_type == "PEA"
        assert portfolios[0].label == "MR DUPONT Jean"
        assert portfolios[0].asset_count == 20
        assert portfolios[1].id == "508TI00000000001EUR"
        assert portfolios[1].account_type == "CTO"
        assert portfolios[1].asset_count == 0
        assert "/fr/mon-compte/portefeuilles" in mock_get.call_args.args[0]

    @pytest.mark.asyncio
    async def test_list_portfolios_uses_card_number_as_name_and_id(self):
        client = BourseDirectClient()
        response = MagicMock()
        response.text = """
        <div id="cards-container">
          <div class="card" data-testid="card-0">
            <span class="asset-count">3 actifs</span>
            <span data-testid="card-type-0">PEA</span>
            <span data-testid="card-numbers-0">EXAMPLE-ACCOUNT-1</span>
            <span data-testid="card-label-0">Example account holder</span>
          </div>
          <div class="card" data-id="LEGACY-ACCOUNT-2" data-testid="card-1">
            <span class="asset-count">0 actifs</span>
            <span data-testid="card-type-1">CTO</span>
            <span data-testid="card-label-1">Example account holder</span>
          </div>
        </div>
        """
        response.raise_for_status = MagicMock()

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ):
                portfolios = await client.list_portfolios()

        assert len(portfolios) == 2
        assert portfolios[0].id == "EXAMPLE-ACCOUNT-1"
        assert portfolios[0].name == "EXAMPLE-ACCOUNT-1"
        assert portfolios[0].account_type == "PEA"
        assert portfolios[0].label == "Example account holder"
        assert portfolios[0].asset_count == 3
        assert portfolios[1].id == "LEGACY-ACCOUNT-2"
        assert portfolios[1].name == "LEGACY-ACCOUNT-2"
        assert portfolios[1].account_type == "CTO"
        assert portfolios[1].asset_count == 0

    @pytest.mark.asyncio
    async def test_list_portfolios_empty_page(self):
        client = BourseDirectClient()
        response = MagicMock()
        response.text = "<html><body>No portfolios</body></html>"
        response.raise_for_status = MagicMock()

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ):
                portfolios = await client.list_portfolios()

        assert portfolios == []

    @pytest.mark.asyncio
    async def test_list_portfolios_raises_on_error(self):
        client = BourseDirectClient()

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "get",
                new_callable=AsyncMock,
                side_effect=httpx.HTTPStatusError(
                    "Forbidden", request=MagicMock(), response=MagicMock(status_code=403)
                ),
            ):
                with pytest.raises(httpx.HTTPStatusError):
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
    """Test portfolio positions listing."""

    _sample_html = """
    <div class="position-row PositionDetails-module_positionRow_4EfWS">
      <div class="PositionDetails-module_clickable_CY-8u">
        <div class="PositionsConsolidated-module_positionConsolidated_CYw76">
          <a href="/api/instrument/redirect/XPAR/CS/EUR">
            <span>AXA</span>
            <span>XPAR › CS</span>
          </a>
          <span>47.00 EUR</span>
          <span>+2.04 %</span>
        </div>
        <div>
          <strong>8</strong>
          <span>PRU : 18.9807 €</span>
          <span>+147.62 %</span>
          <span>376.00 €</span>
          <span>+224.15 €</span>
          <span>5%</span>
        </div>
      </div>
    </div>
    <div class="position-row PositionDetails-module_positionRow_4EfWS">
      <div class="PositionDetails-module_clickable_CY-8u">
        <div class="PositionsConsolidated-module_positionConsolidated_CYw76">
          <a href="/api/instrument/redirect/XPAR/EN/EUR">
            <span>Bouygues SA</span>
            <span>XPAR › EN</span>
          </a>
          <span>45.42 EUR</span>
          <span>+3.51 %</span>
        </div>
        <div>
          <strong>7</strong>
          <span>PRU : 31.9786 €</span>
          <span>+42.03 %</span>
          <span>317.94 €</span>
          <span>+94.09 €</span>
          <span>4%</span>
        </div>
      </div>
    </div>
    """

    @pytest.mark.asyncio
    async def test_list_positions_parses_rows(self):
        client = BourseDirectClient()
        response = MagicMock()
        response.text = self._sample_html
        response.raise_for_status = MagicMock()

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ) as mock_get:
                positions = await client.list_positions("508TI00000000000EUR")

        assert len(positions) == 2
        assert positions[0].ticker == "CS"
        assert positions[0].market == "XPAR"
        assert positions[0].currency == "EUR"
        assert positions[0].quantity == 8
        assert positions[0].current_price == 47.0
        assert positions[0].valuation == 376.0
        assert positions[0].pru == 18.9807
        assert positions[0].gain_loss == 224.15
        assert positions[0].weight == 5.0
        assert positions[1].ticker == "EN"
        assert positions[1].quantity == 7
        assert "/fr/mon-compte/portefeuilles" in mock_get.call_args.args[0]

    @pytest.mark.asyncio
    async def test_list_positions_empty_page(self):
        client = BourseDirectClient()
        response = MagicMock()
        response.text = "<html><body>No positions</body></html>"
        response.raise_for_status = MagicMock()

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ):
                positions = await client.list_positions("508TI00000000000EUR")

        assert positions == []

    @pytest.mark.asyncio
    async def test_list_positions_raises_on_error(self):
        client = BourseDirectClient()

        with patch("asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "get",
                new_callable=AsyncMock,
                side_effect=httpx.HTTPStatusError(
                    "Forbidden", request=MagicMock(), response=MagicMock(status_code=403)
                ),
            ):
                with pytest.raises(httpx.HTTPStatusError):
                    await client.list_positions("508TI00000000000EUR")

    @pytest.mark.asyncio
    async def test_position_dataclass(self):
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
        # Not yet verified against a stable endpoint (see TODO.md).
        assert caps.transactions is False
        assert caps.cash is False
        assert caps.portfolio_value_history is False

    def test_capabilities_frozen(self):
        from connectors_contract import Capabilities

        client = BourseDirectClient()
        caps = client.capabilities
        with pytest.raises(Exception):
            caps.positions = False  # type: ignore[misc]
