"""Portfolio models and WebSocket-backed portfolio API mixin."""

from __future__ import annotations

import asyncio
import datetime
import json
from dataclasses import dataclass, field, replace
from typing import Any, AsyncIterator

import httpx
from connectors_contract import CashBalance
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from .core import ClientCore
from .exceptions import BourseDirectDataError


PORTFOLIO_SOCKET_URL = (
    "wss://www.boursedirect.fr/backend/portfolio/"
    "?EIO=3&transport=websocket"
)

DEMO_PORTFOLIO_MARKER = "508TI980"
"""Portfolio id fragment identifying the demo account (ignored everywhere)."""


def _as_date(value: Any) -> datetime.date | None:
    """Best-effort conversion of a date bound to ``datetime.date``.

    Accepts ``datetime.date`` instances and ISO-8601 date strings (a full
    ISO timestamp is truncated to its date part). Returns ``None`` for
    anything else, including empty or unparseable values.
    """
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            return datetime.date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def _trade_date(trade: Trade) -> datetime.date | None:
    """Parse a trade's ISO execution date, or ``None`` when unparseable."""
    return _as_date(trade.date)


def _filter_order_by_date(
    order: Order,
    from_date: datetime.date | None,
    to_date: datetime.date | None,
) -> Order | None:
    """Filter an order's trades to the inclusive ``[from_date, to_date]`` window.

    Returns the order with ``trades`` trimmed to the window, or ``None``
    when the order must be excluded: orders with no trades (a trade-less
    order cannot be date-matched) and orders whose trades are all
    unparseable are excluded whenever a filter is active.
    """
    kept: list[Trade] = []
    for trade in order.trades:
        trade_date = _trade_date(trade)
        if trade_date is None:
            continue
        if from_date is not None and trade_date < from_date:
            continue
        if to_date is not None and trade_date > to_date:
            continue
        kept.append(trade)
    if not kept:
        return None
    return replace(order, trades=kept)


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
    """A single position (holding) in a portfolio.

    Mirrors the ``position.snapshot`` / ``position.update`` Socket.IO
    payloads sent by the Bourse Direct portfolio service.
    """

    name: str
    """Instrument name, e.g. ``AXA``."""

    ticker: str
    """Ticker symbol, e.g. ``CS``."""

    market: str
    """Exchange/market code, e.g. ``XPAR``, ``XMAD``, ``XETR``."""

    currency: str
    """Currency, e.g. ``EUR``."""

    quantity: float
    """Number of shares/units held (fractional for some instruments)."""

    current_price: float
    """Current market price per unit (``share.last``)."""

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

    isin: str | None = None
    """ISIN code of the instrument, e.g. ``FR0014004L86``."""

    portfolio: str | None = None
    """Portfolio (account) identifier the position belongs to."""

    instrument_id: str | None = None
    """Position key from the payload (``key``), e.g.
    ``FR0014004L86-XPAR-EUR-cash``; used for upserts."""

    ownership: str | None = None
    """Ownership role, e.g. ``holder``."""

    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    """Original Socket.IO payload, for fields not modelled above."""


@dataclass
class PortfolioSnapshot:
    """One portfolio snapshot collected over a single WebSocket session."""

    positions: list["Position"]
    orders: list["Order"]
    balance: "Balance | None"


@dataclass
class Balance:
    """Cash and portfolio valuations of a portfolio.

    Mirrors the ``balance.snapshot`` / ``balance.update`` Socket.IO
    payloads sent by the Bourse Direct portfolio service.
    """

    portfolio: str
    """Portfolio (account) identifier."""

    cash_valuation: float | None = None
    """Cash valuation (``cash_valuation.current``)."""

    portfolio_valuation: float | None = None
    """Securities valuation (``portfolio_valuation.current``)."""

    total: float | None = None
    """Total account value (``total.current``)."""

    buying_power_cash: float | None = None
    """Buying power in cash (``buying_power.cash``)."""

    buying_power_srd: float | None = None
    """Buying power in SRD (``buying_power.srd``)."""

    date_current: str | None = None
    """Current valuation date label, e.g. ``21/12``."""

    date_last: str | None = None
    """Previous valuation date label, e.g. ``18/12``."""

    raw: dict[str, Any] = field(default_factory=dict, repr=False)
    """Original Socket.IO payload, for fields not modelled above."""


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

    async def _socket_session(
        self,
        portfolio_id: str,
        *,
        max_seconds: float,
    ) -> AsyncIterator[tuple[str, Any]]:
        """Run one authenticated portfolio WebSocket session.

        Performs the Engine.IO v3 handshake (``0`` open packet → send
        ``40``, answer heartbeat ``2`` with ``3``), waits for the
        Socket.IO ``authorized`` event, emits ``subscribe.all`` for
        *portfolio_id* (exactly like the browser portfolio app), then
        yields every subsequent ``42[...]`` event as a
        ``(name, payload)`` tuple until the server closes the connection
        or *max_seconds* elapse.

        The caller consumes the async generator; cleanup (closing the
        socket) happens when the generator is closed or exhausted.

        Raises:
            BourseDirectDataError: The server sent an ``error`` event,
                the ``authorized`` payload was invalid, or the socket
                closed before authorization completed.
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
                async with asyncio.timeout(max_seconds):
                    async for packet in socket:
                        if packet == "2":
                            await socket.send("3")
                            continue
                        if packet.startswith("0"):
                            # Engine.IO open packet; connect the default
                            # Socket.IO namespace.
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
                            # Hand the account list to the caller before
                            # subscribing; the caller decides whether to
                            # stop the session (list_portfolios) or keep
                            # consuming events (orders/positions/balance).
                            yield "authorized", event[1]
                            # Socket.IO event packet: "42" + JSON array.
                            await socket.send(
                                "42"
                                + json.dumps(
                                    ["subscribe.all", portfolio_id],
                                    separators=(",", ":"),
                                )
                            )
                            authorized = True
                            continue
                        if not authorized:
                            continue
                        payload = event[1] if len(event) >= 2 else None
                        yield name, payload
                if not authorized:
                    raise BourseDirectDataError(
                        "Bourse Direct closed the portfolio WebSocket "
                        "without an authorized event"
                    )
        except BourseDirectDataError:
            raise
        except (TimeoutError, ConnectionClosed, WebSocketException) as exc:
            raise BourseDirectDataError(
                "Could not communicate with the Bourse Direct portfolio WebSocket"
            ) from exc

    async def list_portfolios(self) -> list[Portfolio]:
        """Return trading accounts reported by the authenticated Socket.IO session.

        Engine.IO v3 uses ``0`` for its open packet and ``2``/``3`` for
        heartbeat ping/pong. Socket.IO event packets start with ``42``; the
        server sends the ``authorized`` event after the namespace connects.
        """
        try:
            async for name, payload in self._socket_session("", max_seconds=15):
                if name == "authorized":
                    return self._parse_portfolios(payload)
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
        from_date: datetime.date | str | None = None,
        to_date: datetime.date | str | None = None,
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

        When *from_date* and/or *to_date* are given (``datetime.date`` or
        ISO date strings), filtering happens client-side: an order is
        yielded only if at least one of its trades falls within the
        inclusive ``[from_date, to_date]`` window, and its ``trades`` list
        is trimmed to the trades inside that window. Orders with no
        trades, or whose trade dates are all unparseable, are excluded
        while a filter is active.
        """
        start = _as_date(from_date)
        end = _as_date(to_date)
        filtering = start is not None or end is not None
        try:
            last_event = asyncio.get_running_loop().time()
            async for name, payload in self._socket_session(
                portfolio_id, max_seconds=max_seconds
            ):
                if name == "authorized":
                    last_event = asyncio.get_running_loop().time()
                    continue
                if name in ("order.snapshot", "order.update"):
                    if not isinstance(payload, dict):
                        continue
                    order = self._parse_order(payload)
                    if order is None:
                        continue
                    if filtering:
                        order = _filter_order_by_date(order, start, end)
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

        Keyword arguments *from_date* and *to_date* (``datetime.date`` or
        ISO date strings) filter client-side by trade date: only orders
        with at least one trade inside the inclusive window are returned,
        with their ``trades`` list trimmed to that window.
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
        if DEMO_PORTFOLIO_MARKER in portfolio:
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

    async def stream_positions(
        self,
        portfolio_id: str,
        *,
        settle_seconds: float = 5.0,
        max_seconds: float = 60.0,
    ) -> AsyncIterator[Position]:
        """Stream position events for a portfolio over the Socket.IO service.

        Connects to the portfolio WebSocket, waits for the ``authorized``
        event, emits ``subscribe.all`` for *portfolio_id* (exactly like the
        browser portfolio app), then yields a :class:`Position` for every
        ``position.snapshot`` and ``position.update`` event the server
        pushes.

        The server pushes the known positions right after the subscription
        and then only sends updates when a position changes. The generator
        stops once *settle_seconds* have elapsed without any new event
        (bounded by *max_seconds*), so it can be used both for an initial
        snapshot fetch and for long-lived monitoring. Pass
        ``settle_seconds=0`` to disable the quiet-period stop and rely on
        *max_seconds* alone.

        Positions belonging to the demo account (portfolio id containing
        ``508TI980``, which the browser app ignores) are skipped.
        """
        try:
            last_event = asyncio.get_running_loop().time()
            async for name, payload in self._socket_session(
                portfolio_id, max_seconds=max_seconds
            ):
                if name == "authorized":
                    last_event = asyncio.get_running_loop().time()
                    continue
                if name in ("position.snapshot", "position.update"):
                    if not isinstance(payload, dict):
                        continue
                    position = self._parse_position(payload)
                    if position is None:
                        continue
                    last_event = asyncio.get_running_loop().time()
                    yield position
                    # Stop once the server has been quiet for
                    # settle_seconds since the last event.
                    if (
                        settle_seconds
                        and asyncio.get_running_loop().time() - last_event
                        >= settle_seconds
                    ):
                        return
                    continue
                # Any other event (order/balance updates) keeps the
                # connection alive but carries no position data.
                last_event = asyncio.get_running_loop().time()
        except BourseDirectDataError:
            raise
        except (TimeoutError, ConnectionClosed, WebSocketException) as exc:
            raise BourseDirectDataError(
                "Could not retrieve positions from the Bourse Direct WebSocket"
            ) from exc

    async def list_positions(
        self,
        portfolio_id: str,
        *,
        settle_seconds: float = 5.0,
        max_seconds: float = 60.0,
    ) -> list[Position]:
        """Return all positions for a given portfolio.

        Positions are delivered by the portfolio Socket.IO service as
        ``position.snapshot`` / ``position.update`` events (the same feed
        the browser portfolio app consumes); the previous HTML scraping of
        the portfolio page has been removed.

        This wraps :meth:`stream_positions`: it collects position events
        until the server goes quiet, then returns the positions keyed by
        their ``key`` (last event wins, so ``position.update`` events
        supersede earlier ``position.snapshot`` ones). ``position.destroy``
        events remove positions.

        Parameters
        ----------
        portfolio_id:
            Portfolio identifier, e.g. ``508TI00000000000EUR``.
        settle_seconds:
            Quiet period after which collection stops (0 disables it).
        max_seconds:
            Hard upper bound on the WebSocket session duration.
        """
        positions: dict[str, Position] = {}
        last_event = asyncio.get_running_loop().time()
        async for name, payload in self._socket_session(
            portfolio_id, max_seconds=max_seconds
        ):
            if name == "authorized":
                last_event = asyncio.get_running_loop().time()
                continue
            if name in ("position.snapshot", "position.update"):
                if isinstance(payload, dict):
                    position = self._parse_position(payload)
                    if position is not None:
                        key = position.instrument_id or (
                            f"{position.isin}-{position.market}-{position.currency}"
                        )
                        positions[key] = position
                last_event = asyncio.get_running_loop().time()
                # Stop once the server has been quiet for settle_seconds
                # since the last position event.
                if (
                    settle_seconds
                    and asyncio.get_running_loop().time() - last_event >= settle_seconds
                ):
                    break
                continue
            if name == "position.destroy":
                if isinstance(payload, dict):
                    key = payload.get("key")
                    if isinstance(key, str):
                        positions.pop(key, None)
                last_event = asyncio.get_running_loop().time()
                continue
            # Any other event (order/balance updates) keeps the connection
            # alive but carries no position data.
            last_event = asyncio.get_running_loop().time()
        return list(positions.values())

    async def collect_portfolio_snapshot(
        self,
        portfolio_id: str,
        *,
        settle_seconds: float = 5.0,
        max_seconds: float = 20.0,
        from_date: datetime.date | str | None = None,
        to_date: datetime.date | str | None = None,
    ) -> PortfolioSnapshot:
        """Collect positions, orders and balance over one WebSocket session."""

        start = _as_date(from_date)
        end = _as_date(to_date)
        filtering = start is not None or end is not None
        positions: dict[str, Position] = {}
        orders: dict[str, Order] = {}
        balance: Balance | None = None
        last_event = asyncio.get_running_loop().time()

        stream = self._socket_session(portfolio_id, max_seconds=max_seconds)
        try:
            while True:
                remaining = settle_seconds - (
                    asyncio.get_running_loop().time() - last_event
                )
                if settle_seconds and remaining <= 0:
                    break
                try:
                    name, payload = await asyncio.wait_for(
                        anext(stream),
                        timeout=remaining if settle_seconds else max_seconds,
                    )
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    break

                if name == "authorized":
                    last_event = asyncio.get_running_loop().time()
                    continue
                if name in ("position.snapshot", "position.update"):
                    if isinstance(payload, dict):
                        position = self._parse_position(payload)
                        if position is not None:
                            positions[position.instrument_id or position.isin or ""] = position
                elif name == "position.destroy":
                    if isinstance(payload, dict):
                        key = payload.get("key")
                        if isinstance(key, str):
                            positions.pop(key, None)
                elif name in ("order.snapshot", "order.update"):
                    if isinstance(payload, dict):
                        order = self._parse_order(payload)
                        if order is not None:
                            if filtering:
                                order = _filter_order_by_date(order, start, end)
                            if order is not None:
                                orders[order.uuid] = order
                elif name in ("balance.snapshot", "balance.update"):
                    if isinstance(payload, dict):
                        parsed = self._parse_balance(payload)
                        if parsed is not None:
                            balance = parsed

                last_event = asyncio.get_running_loop().time()
        finally:
            await stream.aclose()

        return PortfolioSnapshot(
            positions=list(positions.values()),
            orders=list(orders.values()),
            balance=balance,
        )

    async def get_balance(
        self,
        portfolio_id: str,
        *,
        settle_seconds: float = 5.0,
        max_seconds: float = 60.0,
    ) -> Balance | None:
        """Return the cash/portfolio valuations of a portfolio.

        Balances are delivered by the portfolio Socket.IO service as
        ``balance.snapshot`` / ``balance.update`` events. This method
        collects balance events until the server goes quiet and returns
        the last one (``balance.update`` supersedes ``balance.snapshot``),
        or ``None`` when the server pushed no balance event.

        Note: this reports the aggregate EUR valuations of the account.
        Use :meth:`get_cash` for the contract-compatible representation.
        """
        balance: Balance | None = None
        authorized = False
        stream = self._socket_session(portfolio_id, max_seconds=max_seconds)
        last_event = asyncio.get_running_loop().time()
        try:
            while True:
                remaining = settle_seconds - (
                    asyncio.get_running_loop().time() - last_event
                )
                if settle_seconds and remaining <= 0:
                    break
                try:
                    name, payload = await asyncio.wait_for(
                        anext(stream),
                        timeout=remaining if settle_seconds else max_seconds,
                    )
                except StopAsyncIteration:
                    break
                except TimeoutError:
                    break

                if name == "authorized":
                    authorized = True
                elif authorized and name in ("balance.snapshot", "balance.update"):
                    if isinstance(payload, dict):
                        parsed = self._parse_balance(payload)
                        if parsed is not None:
                            balance = parsed
                last_event = asyncio.get_running_loop().time()
        finally:
            await stream.aclose()

        return balance

    async def get_cash(self, portfolio_id: str) -> list[CashBalance]:
        """Return the aggregate Bourse Direct cash balance as EUR.

        Bourse Direct reports a single portfolio-wide cash valuation over
        the balance WebSocket event. The amounts are expressed in EUR.
        """

        balance = await self.get_balance(portfolio_id)
        if balance is None:
            return []
        available = balance.buying_power_cash
        total = balance.cash_valuation
        if available is None and total is None:
            return []
        return [
            CashBalance(
                currency="EUR",
                available=available if available is not None else total,
                unsettled=None,
                total=total,
            )
        ]

    @staticmethod
    def _parse_position(payload: dict[str, Any]) -> Position | None:
        """Convert a ``position.snapshot``/``position.update`` payload.

        Returns ``None`` for payloads that belong to the demo account or
        lack the minimum required fields.
        """
        portfolio = payload.get("portfolio")
        if not isinstance(portfolio, str):
            return None
        if DEMO_PORTFOLIO_MARKER in portfolio:
            # Demo account, ignored by the browser app as well.
            return None

        share = payload.get("share") if isinstance(payload.get("share"), dict) else {}
        quantity = (
            payload.get("quantity") if isinstance(payload.get("quantity"), dict) else {}
        )
        average_price = (
            payload.get("average_price")
            if isinstance(payload.get("average_price"), dict)
            else {}
        )
        market = share.get("market") if isinstance(share.get("market"), dict) else {}

        name = share.get("name")
        ticker = share.get("ticker")
        currency = share.get("currency")
        if not isinstance(name, str) or not isinstance(ticker, str) or not isinstance(
            currency, str
        ):
            return None

        return Position(
            name=name,
            ticker=ticker,
            market=str(share.get("mic") or market.get("mic") or ""),
            currency=currency,
            quantity=_as_float(quantity.get("number")) or 0.0,
            current_price=_as_float(share.get("last")) or 0.0,
            valuation=_as_float(payload.get("valuation")) or 0.0,
            pru=_as_float(average_price.get("number")) or 0.0,
            gain_loss=_as_float(payload.get("forecast")) or 0.0,
            gain_loss_percent=_as_float(payload.get("benchmark")) or 0.0,
            weight=_as_float(payload.get("weight")) or 0.0,
            isin=share.get("isin"),
            portfolio=portfolio,
            instrument_id=payload.get("key"),
            ownership=payload.get("ownership"),
            raw=payload,
        )

    @staticmethod
    def _parse_balance(payload: dict[str, Any]) -> Balance | None:
        """Convert a ``balance.snapshot``/``balance.update`` payload.

        Returns ``None`` for payloads that lack the portfolio identifier.
        """
        portfolio = payload.get("portfolio")
        if not isinstance(portfolio, str):
            return None

        date = payload.get("date") if isinstance(payload.get("date"), dict) else {}
        buying_power = (
            payload.get("buying_power")
            if isinstance(payload.get("buying_power"), dict)
            else {}
        )
        cash = (
            payload.get("cash_valuation")
            if isinstance(payload.get("cash_valuation"), dict)
            else {}
        )
        portfolio_val = (
            payload.get("portfolio_valuation")
            if isinstance(payload.get("portfolio_valuation"), dict)
            else {}
        )
        total = payload.get("total") if isinstance(payload.get("total"), dict) else {}

        return Balance(
            portfolio=portfolio,
            cash_valuation=_as_float(cash.get("current")),
            portfolio_valuation=_as_float(portfolio_val.get("current")),
            total=_as_float(total.get("current")),
            buying_power_cash=_as_float(buying_power.get("cash")),
            buying_power_srd=_as_float(buying_power.get("srd")),
            date_current=date.get("current"),
            date_last=date.get("last"),
            raw=payload,
        )
