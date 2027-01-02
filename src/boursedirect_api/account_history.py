"""Parsing for Bourse Direct's server-rendered account history page."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlparse


class AccountHistoryKind(Enum):
    """Normalized kinds represented in Bourse Direct account history rows."""

    DIVIDEND = "DIVIDEND"
    DIVIDEND_TAX = "DIVIDEND_TAX"
    CASHIN = "CASHIN"
    CASHOUT = "CASHOUT"
    FEE = "FEE"
    INTEREST = "INTEREST"
    FX = "FX"
    TRADE = "TRADE"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class AccountHistoryMovement:
    """One row from Bourse Direct's account history table."""

    portfolio_id: str
    broker_movement_id: str
    operation_date: date
    assignment_date: date
    label: str
    operation: str
    instrument_id: str
    quantity: Decimal | None
    price: Decimal | None
    amount: Decimal | None
    kind: AccountHistoryKind
    raw: tuple[str, ...]


class _PortfolioSelectHTMLParser(HTMLParser):
    """Extract ``nc`` options from the account selector."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_select = False
        self._in_option = False
        self._option_value = ""
        self._option_parts: list[str] = []
        self._option_selected = False
        self.options: list[tuple[str, str]] = []
        self.selected_value = ""
        self.selected_label = ""

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        attributes = {name: value or "" for name, value in attrs}
        if tag == "select" and attributes.get("id") == "nc":
            self._in_select = True
        elif tag == "option" and self._in_select:
            self._in_option = True
            self._option_value = attributes.get("value", "")
            self._option_selected = "selected" in attributes
            self._option_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_option:
            self._option_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "option" and self._in_option:
            label = "".join(self._option_parts).strip()
            self.options.append((self._option_value, label))
            if self._option_selected:
                self.selected_value = self._option_value
                self.selected_label = label
            self._in_option = False
            self._option_parts = []
            self._option_selected = False
        elif tag == "select" and self._in_select:
            self._in_select = False


class _AccountHistoryHTMLParser(HTMLParser):
    """Tolerant parser for the legacy Bourse Direct account history HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._stack: list[tuple[str, dict[str, str]]] = []
        self._in_history_table = False
        self._in_row = False
        self._in_cell = False
        self._cell_parts: list[str] = []
        self._row: list[str] = []
        self._row_instrument_id = ""
        self.rows: list[tuple[str, ...]] = []
        self.instrument_ids: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        attributes = {name: value or "" for name, value in attrs}
        self._stack.append((tag, attributes))

        if tag == "table" and self._inside_history_container():
            self._in_history_table = True
        elif tag == "tr" and self._in_history_table:
            self._in_row = True
            self._row = []
        elif tag == "td" and self._in_row:
            self._in_cell = True
            self._cell_parts = []
        elif tag == "a" and self._in_cell:
            href = attributes.get("href", "")
            values = parse_qs(urlparse(href).query).get("val", [])
            if values:
                self._row_instrument_id = values[0]

    def handle_startendtag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self._in_cell:
            self._row.append("".join(self._cell_parts).strip())
            self._in_cell = False
            self._cell_parts = []
        elif tag == "tr" and self._in_row:
            if len(self._row) == 7:
                self.rows.append(tuple(self._row))
                self.instrument_ids.append(self._row_instrument_id)
            self._in_row = False
            self._row = []
            self._row_instrument_id = ""
        elif tag == "table" and self._in_history_table:
            self._in_history_table = False

        matching_index = -1
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                matching_index = index
                break
        if matching_index >= 0:
            del self._stack[matching_index:]

    def _inside_history_container(self) -> bool:
        return any(
            tag == "div" and attributes.get("id") == "histoCompte"
            for tag, attributes in self._stack
        )


def _parse_date(value: str) -> date | None:
    """Parse a French ``DD/MM/YYYY`` date, returning ``None`` when invalid."""

    try:
        return datetime.strptime(value.strip(), "%d/%m/%Y").date()
    except ValueError:
        return None


def _parse_decimal(value: str) -> Decimal | None:
    """Parse a French monetary or numeric value, including ``--``."""

    text = value.strip()
    if not text or text in {"--", "-"}:
        return None

    text = text.replace("\u00a0", "").replace("\u202f", "")
    text = text.replace(" ", "")
    text = text.replace("€", "").replace("EUR", "")

    if "," in text:
        text = text.replace(".", "").replace(",", ".")

    try:
        result = Decimal(text)
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def _normalize(value: str) -> str:
    """Normalize labels for case- and accent-insensitive classification."""

    decomposed = unicodedata.normalize("NFKD", value)
    without_accents = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return re.sub(r"\s+", " ", without_accents).strip().upper()


def classify_account_history_row(operation: str, amount: Decimal | None) -> AccountHistoryKind:
    """Classify a Bourse Direct account-history operation."""

    normalized = _normalize(operation)

    if normalized.startswith(("ACHAT", "VENTE")):
        return AccountHistoryKind.TRADE
    if normalized.startswith(("COUPON", "DIVIDEND")):
        return AccountHistoryKind.DIVIDEND
    if normalized.startswith(("INTERET", "INTERETS")):
        return AccountHistoryKind.INTEREST
    if normalized.startswith(("IMPOT", "PRELEVEMENT FISCAL")):
        return AccountHistoryKind.DIVIDEND_TAX
    if normalized.startswith(("FRAIS", "CONSERV", "COMMISSION", "TAXE")):
        return AccountHistoryKind.FEE
    if normalized.startswith(("CHANGE", "CONVERSION")):
        return AccountHistoryKind.FX
    if normalized.startswith(("DEPOT", "VERSEMENT", "ESPECES SUR")):
        return AccountHistoryKind.CASHIN
    if normalized.startswith(("RETRAIT", "PRELEVEMENT")):
        return AccountHistoryKind.CASHOUT
    if normalized.startswith(("VIREMENT")):
        if amount is not None and amount < 0:
            return AccountHistoryKind.CASHOUT
        return AccountHistoryKind.CASHIN
    return AccountHistoryKind.UNKNOWN


def _movement_id(
    portfolio_id: str,
    raw: tuple[str, ...],
    occurrence: int,
) -> str:
    """Build a deterministic ID, including duplicates as distinct occurrences."""

    canonical = "\x1f".join((portfolio_id, *raw, str(occurrence)))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"bd-history:{digest}"


def parse_portfolio_history_numbers(html: str) -> dict[str, str]:
    """Map portfolio IDs to Bourse Direct account selector ``nc`` values."""

    parser = _PortfolioSelectHTMLParser()
    parser.feed(html)
    parser.close()

    result: dict[str, str] = {}
    for value, label in parser.options:
        normalized_label = re.sub(r"\s+", "", label).upper()
        match = re.search(r"508TI[0-9A-Z]+EUR", normalized_label)
        if match:
            result[match.group(0)] = value
            continue
        match = re.search(r"508TI[0-9A-Z]+", normalized_label)
        if match:
            result[match.group(0)] = value
    return result


def parse_selected_portfolio_history_number(html: str) -> tuple[str | None, str | None]:
    """Return the selected portfolio ID and its Bourse Direct ``nc`` value."""

    parser = _PortfolioSelectHTMLParser()
    parser.feed(html)
    parser.close()

    match = re.search(r"508TI[0-9A-Z]+EUR", re.sub(r"\s+", "", parser.selected_label).upper())
    return (match.group(0) if match else None), parser.selected_value or None


def parse_account_history_html(
    html: str,
    *,
    portfolio_id: str,
) -> list[AccountHistoryMovement]:
    """Parse account history rows from Bourse Direct's legacy HTML page.

    The page is treated as the authoritative 23-month window exposed by the
    broker. Rows are not filtered here; callers decide their synchronization
    window. Invalid or incomplete rows are skipped rather than guessed.
    """

    parser = _AccountHistoryHTMLParser()
    parser.feed(html)
    parser.close()

    movements: list[AccountHistoryMovement] = []
    duplicate_counts: dict[tuple[str, ...], int] = {}
    for index, raw_row in enumerate(parser.rows):
        operation_date = _parse_date(raw_row[0])
        assignment_date = _parse_date(raw_row[1])
        if operation_date is None or assignment_date is None:
            continue

        amount = _parse_decimal(raw_row[6])
        kind = classify_account_history_row(raw_row[3], amount)
        duplicate_counts[raw_row] = duplicate_counts.get(raw_row, 0) + 1
        movements.append(
            AccountHistoryMovement(
                portfolio_id=portfolio_id,
                broker_movement_id=_movement_id(
                    portfolio_id,
                    raw_row,
                    duplicate_counts[raw_row],
                ),
                operation_date=operation_date,
                assignment_date=assignment_date,
                label=raw_row[2],
                operation=raw_row[3],
                instrument_id=(
                    parser.instrument_ids[index]
                    if index < len(parser.instrument_ids)
                    else ""
                ),
                quantity=_parse_decimal(raw_row[4]),
                price=_parse_decimal(raw_row[5]),
                amount=amount,
                kind=kind,
                raw=raw_row,
            )
        )
    return movements

class AccountHistoryMixin:
    """Fetch Bourse Direct's server-rendered account history."""

    async def get_cash_movements(
        self,
        portfolio_id: str,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> list[AccountHistoryMovement]:
        """Fetch visible account-history rows for one portfolio.

        Bourse Direct exposes this data in the legacy HTML page rather than
        its portfolio WebSocket. The page is limited by the broker to its
        currently visible history (normally the latest 23 months).
        """

        from .exceptions import BourseDirectDataError

        history_url = f"{self.BASE_URL}/priv/new/historique-de-compte.php"
        try:
            selector_response = await self.session.get(
                history_url,
                headers={
                    "Accept": (
                        "text/html,application/xhtml+xml,application/xml;q=0.9,"
                        "image/avif,image/webp,*/*;q=0.8"
                    ),
                    "Accept-Language": "fr-FR,fr;q=0.9",
                    "Referer": f"{self.BASE_URL}/fr/page/historique-de-compte",
                    "Upgrade-Insecure-Requests": "1",
                    "Priority": "u=0, i",
                },
                follow_redirects=True,
            )
            selector_response.raise_for_status()
            final_url = str(selector_response.url)
            if "historique-de-compte.php" not in final_url:
                raise BourseDirectDataError(
                    "La page d'historique de compte Bourse Direct a redirigé "
                    f"vers {final_url} ; la session est probablement expirée."
                )
            if 'id="nc"' not in selector_response.text:
                selector_response = await self.session.get(
                    history_url,
                    params={"ong": 3, "nc": 1},
                    headers={
                        "Accept": "text/html",
                        "Referer": history_url,
                    },
                    follow_redirects=True,
                )
                selector_response.raise_for_status()
                final_url = str(selector_response.url)
            if 'id="nc"' not in selector_response.text:
                preview = " ".join(selector_response.text.split())[:500]
                content_type = selector_response.headers.get("content-type", "")
                raise BourseDirectDataError(
                    "La page d'historique de compte Bourse Direct ne contient "
                    "pas le sélecteur de portefeuille attendu "
                    f"(final_url={final_url}, content-type={content_type}, "
                    f"body_preview={preview!r})."
                )
            portfolio_numbers = parse_portfolio_history_numbers(selector_response.text)
            selected_portfolio_id, selected_number = (
                parse_selected_portfolio_history_number(selector_response.text)
            )
            normalized_portfolio_id = re.sub(r"\s+", "", portfolio_id).upper()
            portfolio_number = portfolio_numbers.get(normalized_portfolio_id)
            history_html = selector_response.text
            selected_matches_request = False
            if (
                selected_portfolio_id is not None
                and re.sub(r"\s+", "", selected_portfolio_id).upper()
                == normalized_portfolio_id
                and selected_number is not None
            ):
                portfolio_number = selected_number
                selected_matches_request = True
            elif portfolio_number is None:
                normalized_numbers = {
                    re.sub(r"\s+", "", key).upper(): value
                    for key, value in portfolio_numbers.items()
                }
                portfolio_number = normalized_numbers.get(normalized_portfolio_id)
            if portfolio_number is None:
                available = ", ".join(sorted(portfolio_numbers)) or "aucun"
                raise BourseDirectDataError(
                    "Le portefeuille "
                    f"{normalized_portfolio_id} n'est pas présent dans le "
                    "sélecteur de l'historique de compte Bourse Direct "
                    f"(portefeuilles disponibles: {available})."
                )

            if not selected_matches_request:
                response = await self.session.get(
                    history_url,
                    params={"ong": 3, "nc": portfolio_number},
                    headers={
                        "Accept": "text/html",
                        "Referer": history_url,
                    },
                    follow_redirects=True,
                )
                response.raise_for_status()
                history_html = response.text
        except BourseDirectDataError:
            raise
        except Exception as exc:
            raise BourseDirectDataError(
                "Impossible de lire l'historique de compte Bourse Direct"
            ) from exc

        movements = parse_account_history_html(
            history_html,
            portfolio_id=portfolio_id,
        )
        return [
            movement
            for movement in movements
            if (from_date is None or movement.operation_date >= from_date)
            and (to_date is None or movement.operation_date <= to_date)
        ]
