"""Portfolio models and WebSocket-backed portfolio API mixin."""

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from .core import ClientCore
from .exceptions import BourseDirectDataError


PORTFOLIO_SOCKET_URL = (
    "wss://www.boursedirect.fr/backend/portfolio/"
    "?EIO=3&transport=websocket"
)


def _as_float(value: Any) -> float | None:
    """Best-effort conversion of a payload number (string or numeric) to float."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class Portfolio:
    """A single portfolio (account) on Bourse Direct."""

    id: str
    """Portfolio identifier, e.g. ``508TI00000000000EUR``."""

    account_type: str
    """Account type: ``PEA``, ``CTO``, …"""

    label: str
    """Account holder label, e.g. ``MR DOE John``."""

    asset_count: int
    """Number of assets held (0 when empty)."""

    @property
    def name(self) -> str:
        """Visible account name shown in the portfolio card."""
        return self.id


@dataclass
class Position:
    """A single position (holding) in a portfolio."""

    name: str
    """Instrument name, e.g. ``AXA``."""

    ticker: str
    """Ticker symbol, e.g. ``CS``."""

    market: str
    """Exchange/market code, e.g. ``XPAR``, ``XMAD``, ``XETR``."""

    currency: str
    """Currency, e.g. ``EUR``."""

    quantity: int
    """Number of shares/units held."""

    current_price: float
    """Current market price per unit."""

    valuation: float
    """Total valuation (quantity × current_price)."""

    pru: float
    """Prix de revient unitaire (average cost per unit)."""

    gain_loss: float
    """Absolute gain/loss in currency units (positive = profit)."""

    gain_loss_percent: float
    """Gain/loss as a percentage of cost basis."""

    weight: float
    """Weight of this position in the portfolio (0–100 %)."""


@dataclass
class Trade:
    """A single execution (fill) of an order."""

    date: str
    """ISO-8601 execution timestamp."""

    quantity: float
    """Number of units executed."""

    price: float
    """Execution price per unit."""

    avg_price: float
    """Average execution price of the order up to this trade."""

    market_mic: str | None = None
    """MIC code of the execution venue, e.g. ``XPAR``."""

    market_name: str | None = None
    """Human-readable venue name, e.g. ``EURONEXT PARIS``."""


@dataclass
class Order:
    """An order (and its execution history) in a portfolio.

    Mirrors the ``order.snapshot`` / ``order.update`` Socket.IO payloads
    sent by the Bourse Direct portfolio service.
    """

    uuid: str
    """Order unique identifier."""

    portfolio: str
    """Portfolio (account) identifier the order belongs to."""

    side: str
    """``buy`` or ``sell``."""

    order_type: str
    """Order type, e.g. ``limit``, ``market``, ``stop``, ``TAL``."""

    status: str
    """Order status, e.g. ``market.new``, ``market.filled``, ``market.cancel``."""

    instrument_name: str | None = None
    """Instrument name, e.g. ``BNP PARIBAS``."""

    isin: str | None = None
    """ISIN code of the instrument."""

    ticker: str | None = None
    """Ticker symbol, e.g. ``BNP``."""

    currency: str | None = None
    """Quotation currency, e.g. ``EUR``."""

    mic: str | None = None
    """MIC code of the trading venue."""

    quantity_asked: float | None = None
    """Quantity requested when the order was placed."""

    quantity_left: float | None = None
    """Quantity still to be executed."""

    quantity_traded: float | None = None
    """Quantity already executed."""

    limit_price: float | None = None
    """Limit price (``price.limit``)."""

    stop_price: float | None = None
    """Stop price (``price.stop``)."""

    execution_price: float | None = None
    """Execution price for market orders."""

    settlement: str | None = None
    """``cash`` (comptant) or ``srd``."""

    creation_date: str | None = None
    """ISO-8601 order creation timestamp."""

    validity_date: str | None = None
    """ISO-8601 order validity timestamp."""

    execution_date: str | None = None
    """ISO-8601 last execution timestamp, when available."""

    trades: list[Trade] = field(default_factory=list)
    """Execution history of the order (the transaction records)."""

    fees_total: float | None = None
    """Total fees amount reported for the order."""

    fce_plus_minus_value: float | None = None
    """Realized gain/loss used for the FCE (fiscal) report."""

    nature: str | None = None
    """``simple`` or ``smart`` order."""

    is_cancellable: bool = False
    """Whether the order can still be cancelled."""

    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    """Original Socket.IO payload, for fields not modelled above."""


class PortfolioMixin(ClientCore):
    """Portfolio and position queries."""

    async def list_portfolios(self) -> list[Portfolio]:
        """Return trading accounts reported by the authenticated Socket.IO session.

        Engine.IO v3 uses ``0`` for its open packet and ``2``/``3`` for
        heartbeat ping/pong. Socket.IO event packets start with ``42``; the
        server sends the ``authorized`` event after the namespace connects.
        """
        headers = self._socket_headers()

        try:
            async with connect(
                PORTFOLIO_SOCKET_URL,
                additional_headers=headers,
                open_timeout=10,
                close_timeout=2,
            ) as socket:
                async with asyncio.timeout(15):
                    async for packet in socket:
                        if packet == "2":
                            await socket.send("3")
                            continue
                        if packet.startswith("0"):
                            # Engine.IO open packet; connect the default Socket.IO namespace.
                            await socket.send("40")
                            continue
                        if packet == "40" or packet.startswith("40{"):
                            continue
                        if packet.startswith("42"):
                            event = json.loads(packet[2:])
                            if (
                                isinstance(event, list)
                                and len(event) >= 2
                                and event[0] == "authorized"
                            ):
                                return self._parse_portfolios(event[1])
                            if isinstance(event, list) and event and event[0] == "error":
                                raise BourseDirectDataError(
                                    f"Portfolio WebSocket returned an error: {event[1:]!r}"
                                )
        except BourseDirectDataError:
            raise
        except (TimeoutError, ConnectionClosed, WebSocketException) as exc:
            raise BourseDirectDataError(
                "Could not retrieve portfolios from the Bourse Direct WebSocket"
            ) from exc

        raise BourseDirectDataError(
            "Bourse Direct closed the portfolio WebSocket without an authorized event"
        )

    def _socket_headers(self) -> dict[str, str]:
        """Build browser-like headers for the portfolio WebSocket handshake."""
        request = httpx.Request("GET", PORTFOLIO_SOCKET_URL)
        self.session.cookies.set_cookie_header(request)
        return {
            "Cookie": request.headers.get("cookie", ""),
            "Origin": self.BASE_URL,
            "User-Agent": self.session.headers["User-Agent"],
            "Accept-Language": self.session.headers.get(
                "Accept-Language", "fr-FR,fr;q=0.9"
            ),
        }

    async def stream_orders(
        self,
        portfolio_id: str,
        *,
        settle_seconds: float = 5.0,
        max_seconds: float = 60.0,
    ) -> AsyncIterator[Order]:
        """Stream order events for a portfolio over the Socket.IO service.

        Connects to the portfolio WebSocket, waits for the ``authorized``
        event, emits ``subscribe.all`` for *portfolio_id* (exactly like the
        browser portfolio app), then yields an :class:`Order` for every
        ``order.snapshot`` and ``order.update`` event the server pushes.

        The server pushes the known orders right after the subscription and
        then only sends updates when an order changes. The generator stops
        once *settle_seconds* have elapsed without any new event (bounded by
        *max_seconds*), so it can be used both for an initial history fetch
        and for long-lived monitoring. Pass ``settle_seconds=0`` to disable
        the quiet-period stop and rely on *max_seconds* alone.

        Orders belonging to the demo account (portfolio id containing
        ``508TI980``, which the browser app ignores) are skipped.
        """
        headers = self._socket_headers()
        try:
            async with connect(
                PORTFOLIO_SOCKET_URL,
                additional_headers=headers,
                open_timeout=10,
                close_timeout=2,
            ) as socket:
                authorized = False
                last_event = asyncio.get_running_loop().time()
                async with asyncio.timeout(max_seconds):
                    async for packet in socket:
                        if packet == "2":
                            await socket.send("3")
                            continue
                        if packet.startswith("0"):
                            # Engine.IO open packet; connect the default namespace.
                            await socket.send("40")
                            continue
                        if packet == "40" or packet.startswith("40{"):
                            continue
                        if not packet.startswith("42"):
                            continue
                        event = json.loads(packet[2:])
                        if not isinstance(event, list) or not event:
                            continue
                        name = event[0]
                        if name == "error":
                            raise BourseDirectDataError(
                                f"Portfolio WebSocket returned an error: {event[1:]!r}"
                            )
                        if name == "authorized":
                            if not isinstance(event[1], dict) or not isinstance(
                                event[1].get("portfolios"), list
                            ):
                                raise BourseDirectDataError(
                                    "Portfolio WebSocket returned invalid account data"
                                )
                            # Socket.IO event packet: "42" + JSON array.
                            await socket.send(
                                "42"
                                + json.dumps(
                                    ["subscribe.all", portfolio_id],
                                    separators=(",", ":"),
                                )
                            )
                            authorized = True
                            last_event = asyncio.get_running_loop().time()
                            continue
                        if not authorized:
                            continue
                        if name in ("order.snapshot", "order.update"):
                            if len(event) < 2 or not isinstance(event[1], dict):
                                continue
                            order = self._parse_order(event[1])
                            if order is None:
                                continue
                            last_event = asyncio.get_running_loop().time()
                            yield order
                            # Stop once the server has been quiet for
                            # settle_seconds since the last event.
                            if (
                                settle_seconds
                                and asyncio.get_running_loop().time() - last_event
                                >= settle_seconds
                            ):
                                return
                            continue
                        # Any other event (balance/position updates) keeps the
                        # connection alive but carries no order data.
                        last_event = asyncio.get_running_loop().time()
        except BourseDirectDataError:
            raise
        except (TimeoutError, ConnectionClosed, WebSocketException) as exc:
            raise BourseDirectDataError(
                "Could not retrieve orders from the Bourse Direct WebSocket"
            ) from exc

    async def list_transactions(self, portfolio_id: str, **kwargs: Any) -> list[Order]:
        """Return the orders (with their execution history) of a portfolio.

        Convenience wrapper around :meth:`stream_orders`: collects every
        order event until the server goes quiet, then returns the orders
        keyed by ``uuid`` (last event wins, so ``order.update`` events
        supersede earlier ``order.snapshot`` ones). Each order's ``trades``
        list is the per-execution transaction history.
        """
        orders: dict[str, Order] = {}
        async for order in self.stream_orders(portfolio_id, **kwargs):
            orders[order.uuid] = order
        return list(orders.values())

    @staticmethod
    def _parse_order(payload: dict[str, Any]) -> Order | None:
        """Convert an ``order.snapshot``/``order.update`` payload to an Order.

        Returns ``None`` for payloads that belong to the demo account or
        lack the minimum required fields.
        """
        portfolio = payload.get("portfolio")
        uuid = payload.get("uuid")
        if not isinstance(portfolio, str) or not isinstance(uuid, str):
            return None
        if "508TI980" in portfolio:
            # Demo account, ignored by the browser app as well.
            return None

        share = payload.get("share") if isinstance(payload.get("share"), dict) else {}
        quantity = (
            payload.get("quantity") if isinstance(payload.get("quantity"), dict) else {}
        )
        price = payload.get("price") if isinstance(payload.get("price"), dict) else {}
        market = share.get("market") if isinstance(share.get("market"), dict) else {}

        trades: list[Trade] = []
        for item in payload.get("trades") or []:
            if not isinstance(item, dict):
                continue
            trade_market = item.get("market") if isinstance(item.get("market"), dict) else {}
            trades.append(
                Trade(
                    date=str(item.get("date", "")),
                    quantity=_as_float(item.get("quantity")),
                    price=_as_float(item.get("price")),
                    avg_price=_as_float(item.get("avg_price")),
                    market_mic=trade_market.get("mic"),
                    market_name=trade_market.get("name"),
                )
            )

        fees_total = None
        fees = payload.get("fees")
        if isinstance(fees, dict):
            amount = fees.get("amount")
            if isinstance(amount, dict):
                fees_total = _as_float(amount.get("total"))

        return Order(
            uuid=uuid,
            portfolio=portfolio,
            side=str(payload.get("side", "")),
            order_type=str(payload.get("type", "")),
            status=str(payload.get("status", "")),
            instrument_name=share.get("name"),
            isin=share.get("isin"),
            ticker=share.get("ticker"),
            currency=share.get("currency"),
            mic=share.get("mic") or market.get("mic"),
            quantity_asked=_as_float(quantity.get("ask")),
            quantity_left=_as_float(quantity.get("left")),
            quantity_traded=_as_float(quantity.get("trade")),
            limit_price=_as_float(price.get("limit")),
            stop_price=_as_float(price.get("stop")),
            execution_price=_as_float(payload.get("execution_price")),
            settlement=payload.get("settlement"),
            creation_date=payload.get("creation_date"),
            validity_date=payload.get("validity_date"),
            execution_date=payload.get("execution_date"),
            trades=trades,
            fees_total=fees_total,
            fce_plus_minus_value=_as_float(payload.get("FCEPlusMinusValue")),
            nature=payload.get("nature"),
            is_cancellable=bool(payload.get("is_cancellable", False)),
            raw=payload,
        )

    @staticmethod
    def _parse_portfolios(payload: Any) -> list[Portfolio]:
        """Validate the Socket.IO ``authorized`` payload and convert its accounts."""
        if not isinstance(payload, dict) or not isinstance(payload.get("portfolios"), list):
            raise BourseDirectDataError("Portfolio WebSocket returned invalid account data")

        portfolios = []
        for item in payload["portfolios"]:
            if not isinstance(item, dict):
                raise BourseDirectDataError("Portfolio WebSocket returned an invalid account")
            portfolio_id = item.get("id")
            account_type = item.get("type")
            label = item.get("label")
            if not all(isinstance(value, str) for value in (portfolio_id, account_type, label)):
                raise BourseDirectDataError("Portfolio WebSocket account is missing required fields")
            portfolios.append(
                Portfolio(
                    id=portfolio_id,
                    account_type=account_type,
                    label=label,
                    asset_count=0,
                )
            )
        return portfolios

    async def list_positions(self, portfolio_id: str) -> list[Position]:
        """Return all positions for a given portfolio.

        The portfolio page renders positions as HTML rows. This method
        fetches the page and parses each ``.position-row`` element.

        Parameters
        ----------
        portfolio_id:
            Portfolio identifier, e.g. ``508TI00000000000EUR``.
        """
        url = f"{self.BASE_URL}/fr/mon-compte/portefeuilles"
        await asyncio.sleep(1.0)
        resp = await self.session.get(url, headers={"Accept": "text/html"})
        resp.raise_for_status()
        html = resp.text

        # Find the positions container for the given portfolio
        # The page renders all portfolios; positions live inside
        # <div class="position-row ..."> elements.
        positions: list[Position] = []

        # Regex patterns for extracting position data from each row
        # Link: /api/instrument/redirect/{market}/{ticker}/{currency}
        link_re = re.compile(r'/api/instrument/redirect/([^/]+)/([^/]+)/([^/]+)')
        # Quantity: <strong>{n}</strong>
        qty_re = re.compile(r'<strong>\s*(\d+)\s*</strong>')
        # Current price: e.g. "47.00 EUR"
        price_re = re.compile(r'([\d]+(?:[.,]\d+)?)\s*EUR')
        # PRU: "PRU : 18.9807 €"
        pru_re = re.compile(r'PRU\s*:\s*([\d]+(?:[.,]\d+)?)\s*€')
        # Valuation: last large € value before gain/loss
        # Gain/loss: "+224.15 €" or "-105.47 €"
        gain_re = re.compile(r'([+-]?[\d]+(?:[.,]\d+)?)\s*€')
        # Weight: "6%" or "<1%"
        weight_re = re.compile(r'(\d+)%')

        # Find all position rows
        row_re = re.compile(r'<div[^>]*class="position-row[^"]*"[^>]*>(.*?)</div>\s*</div>\s*</div>', re.DOTALL)
        for row_m in row_re.finditer(html):
            row_html = row_m.group(1)

            # Extract market/ticker/currency from link
            link_m = link_re.search(row_html)
            if not link_m:
                continue
            market = link_m.group(1)
            ticker = link_m.group(2)
            currency = link_m.group(3).split('"')[0].split('>')[0]

            # Extract name - look for the instrument name in the row
            # Pattern: text content between the link and the price
            name_m = re.search(r'>([^<]{3,80})</[^>]*>[^>]*>[^>]*>([^<]{2,60})</', row_html)
            if name_m:
                name = name_m.group(2).strip()
            else:
                # Fallback: extract from text content
                text_content = re.sub(r'<[^>]+>', ' ', row_html)
                text_content = re.sub(r'\s+', ' ', text_content).strip()
                # Name is typically the first meaningful text
                name = ticker

            # Extract quantity
            qty_m = qty_re.search(row_html)
            quantity = int(qty_m.group(1)) if qty_m else 0

            # Extract current price (first EUR value)
            price_m = price_re.search(row_html)
            current_price = (
                float(price_m.group(1).replace(",", ".")) if price_m else 0.0
            )

            # Extract PRU
            pru_m = pru_re.search(row_html)
            pru = float(pru_m.group(1).replace(",", ".")) if pru_m else 0.0

            # Extract gain/loss values - find all € values
            gain_matches = gain_re.findall(row_html)
            # Typically: PRU value, valuation, gain/loss
            # Valuation is the second large value, gain/loss is the third
            if len(gain_matches) >= 3:
                valuation = float(gain_matches[-2].replace(",", "."))
                gain_loss = float(gain_matches[-1].replace(",", "."))
            elif len(gain_matches) >= 2:
                valuation = float(gain_matches[-2].replace(",", "."))
                gain_loss = 0.0
            else:
                valuation = current_price * quantity
                gain_loss = 0.0

            # Extract gain/loss percentage
            gl_pct_m = re.search(r'([+-]?[\d,]+)\s*%\s*$', row_html)
            gain_loss_percent = float(gl_pct_m.group(1).replace(',', '')) if gl_pct_m else 0.0

            # Extract weight
            weight_m = weight_re.search(row_html)
            weight = float(weight_m.group(1)) if weight_m else 0.0

            positions.append(
                Position(
                    name=name,
                    ticker=ticker,
                    market=market,
                    currency=currency,
                    quantity=quantity,
                    current_price=current_price,
                    valuation=valuation,
                    pru=pru,
                    gain_loss=gain_loss,
                    gain_loss_percent=gain_loss_percent,
                    weight=weight,
                )
            )
        return positions
