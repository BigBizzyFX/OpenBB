"""Tradable universe and per-asset-class profiles.

Everything the engine needs to treat markets differently lives here: pip size,
the "big figure" step used by the whole-number grid, assumed spreads (as basis
points of price), contract sizes for sizing, and the hours when each market is
actually worth trading.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

CATEGORIES = ("forex", "metals", "indices", "crypto", "stocks", "energy")

# Assumed round-trip friction, in basis points of price, per asset class.
# Deliberately a little pessimistic: signals that only work with zero costs
# are not signals.
SPREAD_BPS = {
    "forex": 1.0,
    "metals": 1.3,
    "indices": 1.5,
    "crypto": 5.0,
    "stocks": 3.0,
    "energy": 4.0,
}


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    category: str
    yahoo: str
    pip: float | None = None  # price increment that counts as one "pip"; None -> derived
    contract: float = 1.0  # units per 1.00 lot (broker CFD style)
    quote: str = "USD"  # quote currency, for USD conversion of risk
    base_step: float | None = None  # override for the whole-number "big figure"
    prime_hours: tuple[int, int] = (0, 24)  # UTC hours [start, end) with best liquidity
    always_on: bool = False  # 24/7 market (crypto)
    min_lot: float = 0.01
    lot_step: float = 0.01
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    def digits_for(self, price: float) -> int:
        if self.category == "forex":
            return 3 if (self.pip or 0.0001) >= 0.01 else 5
        if price >= 1000:
            return 1 if self.category in ("indices", "metals", "crypto") else 2
        if price >= 100:
            return 2
        if price >= 10:
            return 3
        if price >= 1:
            return 4
        return 5

    def pip_size(self, price: float) -> float:
        if self.pip:
            return self.pip
        if self.category == "forex":
            return 0.01 if price > 20 else 0.0001
        return 10 ** (math.floor(math.log10(max(price, 1e-9))) - 2)

    def unit_name(self) -> str:
        if self.category in ("forex",):
            return "pips"
        if self.category in ("stocks", "crypto"):
            return "$"
        return "pts"

    def unit_size(self, price: float) -> float:
        if self.category in ("stocks",):
            return 1.0
        if self.category == "crypto":
            return 1.0
        if self.category == "forex":
            return self.pip_size(price)
        return 1.0 if price >= 100 else (0.1 if price >= 10 else 0.01)

    def big_step(self, price: float) -> float:
        """The 'big figure': the coarsest whole-number grid that matters here."""
        if self.base_step:
            return self.base_step
        pip = self.pip_size(price)
        if self.category == "forex":
            return pip * 100
        decade = 10 ** math.floor(math.log10(max(price, 1e-9)))
        if self.category in ("metals", "indices"):
            return decade / 10
        return decade  # crypto, stocks, energy

    @property
    def spread_bps(self) -> float:
        return SPREAD_BPS[self.category]


def _fx(sym, name, quote="USD", pip=0.0001, hours=(7, 17)):
    y = f"{sym}=X"
    return Instrument(sym, name, "forex", y, pip=pip, contract=100000, quote=quote, prime_hours=hours)


FOREX = [
    _fx("EURUSD", "Euro / US Dollar", hours=(7, 17)),
    _fx("GBPUSD", "British Pound / US Dollar", hours=(7, 17)),
    _fx("USDJPY", "US Dollar / Japanese Yen", quote="JPY", pip=0.01, hours=(0, 17)),
    _fx("AUDUSD", "Australian Dollar / US Dollar", hours=(0, 17)),
    _fx("NZDUSD", "New Zealand Dollar / US Dollar", hours=(0, 17)),
    _fx("USDCAD", "US Dollar / Canadian Dollar", quote="CAD", hours=(12, 21)),
    _fx("USDCHF", "US Dollar / Swiss Franc", quote="CHF", hours=(7, 17)),
    _fx("EURGBP", "Euro / British Pound", quote="GBP", hours=(7, 17)),
    _fx("EURJPY", "Euro / Japanese Yen", quote="JPY", pip=0.01, hours=(0, 17)),
    _fx("GBPJPY", "British Pound / Japanese Yen", quote="JPY", pip=0.01, hours=(0, 17)),
    _fx("AUDJPY", "Australian Dollar / Japanese Yen", quote="JPY", pip=0.01, hours=(0, 12)),
    _fx("EURAUD", "Euro / Australian Dollar", quote="AUD", hours=(0, 17)),
    _fx("GBPCAD", "British Pound / Canadian Dollar", quote="CAD", hours=(7, 21)),
    _fx("EURCHF", "Euro / Swiss Franc", quote="CHF", hours=(7, 17)),
]

METALS = [
    Instrument("XAUUSD", "Gold", "metals", "GC=F", contract=100, prime_hours=(7, 21)),
    Instrument("XAGUSD", "Silver", "metals", "SI=F", contract=5000, prime_hours=(7, 21)),
    Instrument("XPTUSD", "Platinum", "metals", "PL=F", contract=50, prime_hours=(7, 21)),
    Instrument("XCUUSD", "Copper", "metals", "HG=F", contract=25000, prime_hours=(7, 21)),
]

INDICES = [
    Instrument("US500", "S&P 500", "indices", "ES=F", prime_hours=(13, 21)),
    Instrument("NAS100", "Nasdaq 100", "indices", "NQ=F", prime_hours=(13, 21)),
    Instrument("US30", "Dow Jones 30", "indices", "YM=F", prime_hours=(13, 21)),
    Instrument("US2000", "Russell 2000", "indices", "RTY=F", prime_hours=(13, 21)),
    Instrument("GER40", "Germany 40 (DAX)", "indices", "^GDAXI", quote="EUR", prime_hours=(7, 16)),
    Instrument("UK100", "UK 100 (FTSE)", "indices", "^FTSE", quote="GBP", prime_hours=(7, 16)),
    Instrument("FRA40", "France 40 (CAC)", "indices", "^FCHI", quote="EUR", prime_hours=(7, 16)),
    Instrument("JPN225", "Japan 225 (Nikkei)", "indices", "^N225", quote="JPY", prime_hours=(0, 6)),
    Instrument("HK50", "Hong Kong 50", "indices", "^HSI", quote="HKD", prime_hours=(1, 8)),
    Instrument("AUS200", "Australia 200", "indices", "^AXJO", quote="AUD", prime_hours=(0, 6)),
]

CRYPTO = [
    Instrument("BTCUSD", "Bitcoin", "crypto", "BTC-USD", always_on=True),
    Instrument("ETHUSD", "Ethereum", "crypto", "ETH-USD", always_on=True),
    Instrument("SOLUSD", "Solana", "crypto", "SOL-USD", always_on=True),
    Instrument("XRPUSD", "XRP", "crypto", "XRP-USD", always_on=True),
    Instrument("BNBUSD", "BNB", "crypto", "BNB-USD", always_on=True),
    Instrument("DOGEUSD", "Dogecoin", "crypto", "DOGE-USD", always_on=True),
    Instrument("ADAUSD", "Cardano", "crypto", "ADA-USD", always_on=True),
    Instrument("LINKUSD", "Chainlink", "crypto", "LINK-USD", always_on=True),
    Instrument("AVAXUSD", "Avalanche", "crypto", "AVAX-USD", always_on=True),
]

_US = (14, 21)
STOCKS = [
    Instrument(s, n, "stocks", s, prime_hours=_US)
    for s, n in [
        ("AAPL", "Apple"),
        ("MSFT", "Microsoft"),
        ("NVDA", "NVIDIA"),
        ("TSLA", "Tesla"),
        ("AMZN", "Amazon"),
        ("GOOGL", "Alphabet"),
        ("META", "Meta Platforms"),
        ("AMD", "AMD"),
        ("NFLX", "Netflix"),
        ("JPM", "JPMorgan Chase"),
        ("COIN", "Coinbase"),
        ("PLTR", "Palantir"),
    ]
]

ENERGY = [
    Instrument("USOIL", "WTI Crude Oil", "energy", "CL=F", contract=1000, prime_hours=(12, 21)),
    Instrument("UKOIL", "Brent Crude Oil", "energy", "BZ=F", contract=1000, prime_hours=(7, 21)),
    Instrument("NATGAS", "Natural Gas", "energy", "NG=F", contract=10000, prime_hours=(12, 21)),
]

UNIVERSE: list[Instrument] = FOREX + METALS + INDICES + CRYPTO + STOCKS + ENERGY
BY_SYMBOL = {i.symbol: i for i in UNIVERSE}


def get(symbol: str) -> Instrument:
    return BY_SYMBOL[symbol]


# Rough USD value of one unit of each quote currency; refreshed by the scanner
# from live FX prices so risk-per-lot is right for JPY, CAD, etc.
USD_PER_QUOTE_FALLBACK = {
    "USD": 1.0,
    "JPY": 1 / 150.0,
    "CAD": 1 / 1.38,
    "CHF": 1 / 0.88,
    "GBP": 1.27,
    "EUR": 1.08,
    "AUD": 0.65,
    "HKD": 1 / 7.8,
}


def risk_per_lot_usd(inst: Instrument, risk_dist: float, usd_per_quote: dict[str, float]) -> float:
    return risk_dist * inst.contract * usd_per_quote.get(inst.quote, USD_PER_QUOTE_FALLBACK.get(inst.quote, 1.0))
