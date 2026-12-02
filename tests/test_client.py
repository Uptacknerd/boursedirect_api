"""Unit tests for BourseDirectClient."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import keyring
import pytest

from boursedirect_api.client import BourseDirectClient, Portfolio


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
        response = mock_response({"status": "ok"})

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ) as mock_post:
                result = await client.login("user@test.com", "password123")

        assert result == {"status": "ok"}
        assert client.authenticated
        mock_post.assert_awaited_once()
        call_args = mock_post.call_args
        assert "/hub/auth/login" in call_args.args[0]
        assert call_args.kwargs["json"]["username"] == "user@test.com"
        assert call_args.kwargs["json"]["password"] == "password123"

    @pytest.mark.asyncio
    async def test_login_strips_username(self):
        client = BourseDirectClient()
        response = mock_response({"status": "ok"})

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ) as mock_post:
                await client.login("  user@test.com  ", "pass")

        assert mock_post.call_args.kwargs["json"]["username"] == "user@test.com"

    @pytest.mark.asyncio
    async def test_login_saves_session_cookies_without_password(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "session", "sample-cookie-value", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"status": "ok"})

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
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
                "name": "session",
                "value": "sample-cookie-value",
                "domain": ".boursedirect.fr",
                "path": "/",
                "secure": False,
                "expires": None,
            }
        ]
        assert "password123" not in stored


class TestLoginWith2FA:
    """Test 2FA login flow."""

    @pytest.mark.asyncio
    async def test_login_with_2fa_endpoint(self):
        client = BourseDirectClient()
        response = mock_response({"two_factor_required": True})

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ) as mock_post:
                await client.login_with_2fa("user@test.com", "password123")

        assert "/hub/auth/login-2fa" in mock_post.call_args.args[0]

    @pytest.mark.asyncio
    async def test_validate_totp(self):
        client = BourseDirectClient()
        response = mock_response({"status": "authenticated"})

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ) as mock_post:
                result = await client.validate_totp("123456")

        assert result == {"status": "authenticated"}
        assert client.authenticated
        assert "/hub/auth/two-factor/validate-totp" in mock_post.call_args.args[0]
        assert mock_post.call_args.kwargs["json"]["code"] == "123456"

    @pytest.mark.asyncio
    async def test_validate_otp(self):
        client = BourseDirectClient()
        response = mock_response({"status": "authenticated"})

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ) as mock_post:
                result = await client.validate_otp("654321")

        assert result == {"status": "authenticated"}
        assert client.authenticated
        assert "/hub/auth/two-factor/validate-otp" in mock_post.call_args.args[0]

    @pytest.mark.asyncio
    async def test_totp_validation_saves_session_cookies(self):
        client = BourseDirectClient()
        client.session.cookies.set(
            "session", "sample-cookie-value", domain=".boursedirect.fr", path="/"
        )
        response = mock_response({"status": "authenticated"})

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "post", new_callable=AsyncMock, return_value=response
            ):
                with patch.object(keyring, "set_password") as set_password:
                    await client.login_with_2fa("user@test.com", "password")
                    await client.validate_totp("123456")

        set_password.assert_called_once()


class TestSessionManagement:
    """Test session management."""

    @pytest.mark.asyncio
    async def test_restore_session_loads_cookies_from_keyring(self):
        client = BourseDirectClient()

        serialized_cookies = json.dumps(
            [
                {
                    "name": "session",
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
            cookie for cookie in client.session.cookies.jar if cookie.name == "session"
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
            with pytest.raises(ValueError, match="Stored session data is invalid"):
                await client.restore_session("user@test.com")

        assert not client.authenticated

    @pytest.mark.asyncio
    async def test_logout_clears_cookies(self):
        client = BourseDirectClient()
        client.session.cookies.set("test", "value")
        client._username = "user@test.com"
        client._authenticated = True

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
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

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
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

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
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

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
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
        mock_step1 = mock_response(
            {"two_factor_required": True, "method": "totp"}
        )
        mock_step2 = mock_response(
            {"status": "authenticated", "redirect": "/fr/actualites"}
        )

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session,
                "post",
                new_callable=AsyncMock,
                side_effect=[mock_step1, mock_step2],
            ):
                await client.login_with_2fa("user@test.com", "password")
                result = await client.validate_totp("123456")

        assert result["status"] == "authenticated"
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

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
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
    async def test_list_portfolios_empty_page(self):
        client = BourseDirectClient()
        response = MagicMock()
        response.text = "<html><body>No portfolios</body></html>"
        response.raise_for_status = MagicMock()

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
            with patch.object(
                client.session, "get", new_callable=AsyncMock, return_value=response
            ):
                portfolios = await client.list_portfolios()

        assert portfolios == []

    @pytest.mark.asyncio
    async def test_list_portfolios_raises_on_error(self):
        client = BourseDirectClient()

        with patch("boursedirect_api.client.asyncio.sleep", new_callable=AsyncMock):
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
