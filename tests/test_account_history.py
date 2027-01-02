from datetime import date
from decimal import Decimal

from boursedirect_api.account_history import (
    AccountHistoryKind,
    parse_account_history_html,
    parse_portfolio_history_numbers,
)


HTML = """
<html><body>
<div id="histoCompte">
  <table class="datas"><tr>
    <th>Date op&eacute;ration</th><th>Date affectation</th><th>Libell&eacute;</th>
    <th>Op&eacute;ration</th><th>Qt&eacute;</th><th>Cours</th><th>Montant net</th>
  </tr>
  <tr class="row1">
    <td>11/12/2026</td><td>11/12/2026</td>
    <td><a>AM.MSCI ETF</a></td><td>COUPONS</td>
    <td>--</td><td>--</td><td>1,64 &euro;</td>
  </tr>
  <tr class="row2">
    <td>19/11/2026</td><td>19/11/2026</td>
    <td>INPOST RETRAIT OBLIG.</a></td><td>ESPECES SUR O.S.T</td>
    <td>--</td><td>--</td><td>218,40 &euro;</td>
  </tr>
  <tr class="row1">
    <td>26/10/2026</td><td>26/10/2026</td>
    <td><a href="fiche-valeur.php?val=E:SOI&pl=6&nc=1">E:SOI</a></td><td>ACHAT COMPTANT</td>
    <td>3</td><td>111,85 &euro;</td><td>-336,54 &euro;</td>
  </tr>
  <tr><td colspan="3"></td><td colspan="3"></td></tr>
  </table>
</div>
</body></html>
"""


def test_parse_real_portfolio_selector_with_selected_attribute():
    html = """
    <select id="nc" name="nc">
      <option value="1" selected="">508TI00012345678EUR MR JOHN DOE (Compte PEA)</option>
      <option value="2">508TI00098765432EUR MR JOHN DOE (Compte Titre ordinaire)</option>
    </select>
    """
    assert parse_portfolio_history_numbers(html) == {
        "508TI00012345678EUR": "1",
        "508TI00098765432EUR": "2",
    }


def test_parse_portfolio_selector_accepts_spaces_and_account_suffixes():
    html = """
    <select id="nc">
      <option value="1">508TI00012345678EUR MR NAME (Compte PEA)</option>
      <option value="2">508TI00098765432EUR MR NAME (Compte CTO)</option>
    </select>
    """
    assert parse_portfolio_history_numbers(html) == {
        "508TI00012345678EUR": "1",
        "508TI00098765432EUR": "2",
    }


def test_parse_portfolio_selector_normalizes_noisy_identifier():
    html = """
    <select id="nc">
      <option value="1">508TI00012345678EUR MR NAME (Compte PEA)</option>
    </select>
    """
    assert parse_portfolio_history_numbers(html) == {
        "508TI00012345678EUR": "1",
    }


def test_parse_account_history_handles_malformed_html_and_special_values():
    movements = parse_account_history_html(
        HTML,
        portfolio_id="508TI00012345678EUR",
    )

    assert len(movements) == 3
    assert movements[2].instrument_id == "E:SOI"
    assert movements[0].operation_date == date(2026, 12, 11)
    assert movements[0].assignment_date == date(2026, 12, 11)
    assert movements[0].kind is AccountHistoryKind.DIVIDEND
    assert movements[0].quantity is None
    assert movements[0].price is None
    assert movements[0].amount == Decimal("1.64")

    assert movements[1].label == "INPOST RETRAIT OBLIG."
    assert movements[1].kind is AccountHistoryKind.CASHIN
    assert movements[1].amount == Decimal("218.40")

    assert movements[2].kind is AccountHistoryKind.TRADE
    assert movements[2].quantity == Decimal("3")
    assert movements[2].price == Decimal("111.85")
    assert movements[2].amount == Decimal("-336.54")


def test_parse_account_history_generates_stable_unique_ids_for_duplicates():
    duplicate = HTML.replace(
        "<tr><td colspan=\"3\"></td><td colspan=\"3\"></td></tr>",
        """<tr>
            <td>11/12/2026</td><td>11/12/2026</td><td></td>
            <td>COUPONS</td><td>--</td><td>--</td><td>1,64 &euro;</td>
          </tr>
          <tr>
            <td>11/12/2026</td><td>11/12/2026</td><td></td>
            <td>COUPONS</td><td>--</td><td>--</td><td>1,64 &euro;</td>
          </tr>""",
    )

    first = parse_account_history_html(duplicate, portfolio_id="508TI00012345678EUR")
    second = parse_account_history_html(duplicate, portfolio_id="508TI00012345678EUR")

    ids = [movement.broker_movement_id for movement in first]
    assert ids == [movement.broker_movement_id for movement in second]
    assert len(ids) == len(set(ids))

from unittest.mock import AsyncMock, MagicMock

import pytest

from boursedirect_api import BourseDirectClient


@pytest.mark.asyncio
async def test_get_cash_movements_reports_missing_selector_response_details():
    response = MagicMock(
        text="<html><body>session expirée</body></html>",
        url="https://www.boursedirect.fr/priv/new/historique-de-compte.php",
        headers={"content-type": "text/html"},
    )
    response.raise_for_status = MagicMock()

    client = BourseDirectClient()
    client.session.get = AsyncMock(return_value=response)

    with pytest.raises(Exception) as exc_info:
        await client.get_cash_movements("508TI00012345678EUR")

    message = str(exc_info.value)
    assert "sélecteur de portefeuille attendu" in message
    assert "session expirée" in message
    assert "content-type=text/html" in message
    await client.close()


@pytest.mark.asyncio
async def test_get_cash_movements_fetches_a_non_selected_portfolio():
    selector_html = """
    <form><select id="nc">
      <option value="1" selected="">508TI00012345678EUR PEA</option>
      <option value="2">508TI00098765432EUR CTO</option>
    </select></form>
    """
    selector_response = MagicMock(
        text=selector_html,
        url="https://www.boursedirect.fr/priv/new/historique-de-compte.php",
    )
    selector_response.raise_for_status = MagicMock()
    history_response = MagicMock(text=HTML)
    history_response.raise_for_status = MagicMock()

    client = BourseDirectClient()
    client.session.get = AsyncMock(side_effect=[selector_response, history_response])

    movements = await client.get_cash_movements("508TI00098765432EUR")

    assert movements
    assert len(client.session.get.await_args_list) == 2
    assert client.session.get.await_args_list[1].kwargs["params"] == {
        "ong": 3,
        "nc": "2",
    }
    await client.close()


@pytest.mark.asyncio
async def test_get_cash_movements_falls_back_to_nc_1_when_no_query_page_is_empty():
    empty_response = MagicMock(
        text="Erreur :<BR> Pas de compte pour .<BR>",
        url="https://www.boursedirect.fr/priv/new/historique-de-compte.php",
        headers={"content-type": "text/html; charset=ISO-8859-15"},
    )
    empty_response.raise_for_status = MagicMock()
    selector_html = """
    <form><select id="nc">
      <option value="1" selected="">508TI00012345678EUR PEA</option>
      <option value="2">508TI00098765432EUR CTO</option>
    </select></form>
    """
    selector_response = MagicMock(
        text=selector_html,
        url="https://www.boursedirect.fr/priv/new/historique-de-compte.php?ong=3&nc=1",
    )
    selector_response.raise_for_status = MagicMock()

    client = BourseDirectClient()
    client.session.get = AsyncMock(side_effect=[empty_response, selector_response])

    movements = await client.get_cash_movements("508TI00012345678EUR")

    assert movements == []
    assert len(client.session.get.await_args_list) == 2
    assert client.session.get.await_args_list[1].kwargs["params"] == {
        "ong": 3,
        "nc": 1,
    }
    await client.close()


@pytest.mark.asyncio
async def test_get_cash_movements_resolves_portfolio_number_and_filters_dates():
    selector_html = """
    <form><select id="nc">
      <option value="1">508TI00012345678EUR PEA</option>
      <option value="2">508TI00098765432EUR CTO</option>
    </select></form>
    """
    selector_response = MagicMock(
        text=selector_html.replace(
            '<option value="1">', '<option value="1" selected="">'
        ) + HTML,
        url="https://www.boursedirect.fr/priv/new/historique-de-compte.php",
    )
    selector_response.raise_for_status = MagicMock()
    history_response = MagicMock(text=HTML)
    history_response.raise_for_status = MagicMock()

    client = BourseDirectClient()
    client.session.get = AsyncMock(side_effect=[selector_response, history_response])

    movements = await client.get_cash_movements(
        "508TI00012345678EUR",
        from_date=date(2026, 12, 1),
        to_date=date(2026, 12, 31),
    )

    assert [movement.operation for movement in movements] == ["COUPONS"]
    assert "params" not in client.session.get.await_args_list[0].kwargs
    assert client.session.get.await_args_list[0].args[0].endswith(
        "/historique-de-compte.php"
    )
    assert client.session.get.await_args_list[0].kwargs["headers"]["Referer"] == (
        "https://www.boursedirect.fr/fr/page/historique-de-compte"
    )
    await client.close()
