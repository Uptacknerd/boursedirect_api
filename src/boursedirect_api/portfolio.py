"""Portfolio models and HTML-backed portfolio API mixin."""

import asyncio
import re
from dataclasses import dataclass
from html import unescape

from .core import ClientCore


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


class PortfolioMixin(ClientCore):
    """Portfolio and position queries."""

    async def list_portfolios(self) -> list[Portfolio]:
        """Return the list of portfolios (accounts) for the current session.

        The endpoint renders an HTML page with portfolio cards. This method
        fetches the page and parses the card elements to extract portfolio
        information.
        """
        url = f"{self.BASE_URL}/fr/mon-compte/portefeuilles"
        await asyncio.sleep(1.0)
        resp = await self.session.get(url, headers={"Accept": "text/html"})
        resp.raise_for_status()
        html = resp.text

        portfolios: list[Portfolio] = []
        card_re = re.compile(
            r'<div\b(?=[^>]*\bdata-testid=["\']card-\d+["\'])[^>]*>',
            re.IGNORECASE,
        )
        cards = list(card_re.finditer(html))
        for index, card in enumerate(cards):
            end = cards[index + 1].start() if index + 1 < len(cards) else len(html)
            card_block = html[card.start() : end]

            number_m = re.search(
                r'data-testid=["\']card-numbers-\d+["\'][^>]*>\s*([^<]+)',
                card_block,
                re.IGNORECASE,
            )
            card_id_m = re.search(
                r'\bdata-id=["\']([^"\']+)["\']', card_block, re.IGNORECASE
            )
            account_type_m = re.search(
                r'data-testid=["\']card-type-\d+["\'][^>]*>\s*([^<]+)',
                card_block,
                re.IGNORECASE,
            )
            label_m = re.search(
                r'data-testid=["\']card-label-\d+["\'][^>]*>\s*([^<]+)',
                card_block,
                re.IGNORECASE,
            )
            asset_m = re.search(r"(\d+)\s+actif", card_block, re.IGNORECASE)
            account_number_m = number_m or card_id_m

            if account_number_m is None or not account_type_m or not label_m:
                continue

            portfolio_id = unescape(account_number_m.group(1).strip())
            asset_count = int(asset_m.group(1)) if asset_m else 0
            portfolios.append(
                Portfolio(
                    id=portfolio_id,
                    account_type=unescape(account_type_m.group(1).strip()),
                    label=unescape(label_m.group(1).strip()),
                    asset_count=asset_count,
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
