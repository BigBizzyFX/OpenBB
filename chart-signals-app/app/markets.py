"""Market coverage catalogue. `asset_class` selects the strategy and cost model."""
from __future__ import annotations

from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    asset_class: str  # forex | index | stock | crypto
    yahoo: str
    region: str = ""


FOREX = [
    ("EURUSD", "Euro / US Dollar", "EURUSD=X"), ("GBPUSD", "British Pound / US Dollar", "GBPUSD=X"),
    ("USDJPY", "US Dollar / Japanese Yen", "USDJPY=X"), ("AUDUSD", "Australian Dollar / US Dollar", "AUDUSD=X"),
    ("USDCAD", "US Dollar / Canadian Dollar", "USDCAD=X"), ("USDCHF", "US Dollar / Swiss Franc", "USDCHF=X"),
    ("NZDUSD", "New Zealand Dollar / US Dollar", "NZDUSD=X"), ("EURJPY", "Euro / Japanese Yen", "EURJPY=X"),
    ("GBPJPY", "British Pound / Japanese Yen", "GBPJPY=X"), ("EURGBP", "Euro / British Pound", "EURGBP=X"),
]
INDICES = [
    ("SPX", "S&P 500", "^GSPC", "US"), ("NDX", "Nasdaq 100", "^NDX", "US"), ("DJI", "Dow Jones 30", "^DJI", "US"),
    ("DAX", "DAX 40", "^GDAXI", "Germany"), ("FTSE", "FTSE 100", "^FTSE", "UK"), ("N225", "Nikkei 225", "^N225", "Japan"),
    ("HSI", "Hang Seng", "^HSI", "Hong Kong"), ("CAC", "CAC 40", "^FCHI", "France"),
]
STOCKS = [
    ("AAPL", "Apple", "AAPL"), ("MSFT", "Microsoft", "MSFT"), ("NVDA", "NVIDIA", "NVDA"), ("AMZN", "Amazon", "AMZN"),
    ("GOOGL", "Alphabet", "GOOGL"), ("META", "Meta Platforms", "META"), ("TSLA", "Tesla", "TSLA"), ("JPM", "JPMorgan Chase", "JPM"),
]
CRYPTO = [
    ("BTC", "Bitcoin", "BTC-USD"), ("ETH", "Ethereum", "ETH-USD"), ("SOL", "Solana", "SOL-USD"), ("BNB", "BNB", "BNB-USD"),
    ("XRP", "XRP", "XRP-USD"), ("ADA", "Cardano", "ADA-USD"), ("DOGE", "Dogecoin", "DOGE-USD"),
    ("AVAX", "Avalanche", "AVAX-USD"), ("LINK", "Chainlink", "LINK-USD"),
]

INSTRUMENTS: list[Instrument] = (
    [Instrument(s, n, "forex", y) for s, n, y in FOREX]
    + [Instrument(s, n, "index", y, r) for s, n, y, r in INDICES]
    + [Instrument(s, n, "stock", y, "US") for s, n, y in STOCKS]
    + [Instrument(s, n, "crypto", y) for s, n, y in CRYPTO]
)
BY_SYMBOL = {i.symbol: i for i in INSTRUMENTS}
ASSET_CLASSES = ["forex", "index", "stock", "crypto"]

# One-way round-trip cost assumptions (basis points of price) used by the backtester.
COST_BPS = {"forex": 1.5, "index": 2.0, "stock": 3.0, "crypto": 10.0}


def catalogue() -> list[dict]:
    return [asdict(i) for i in INSTRUMENTS]
