"""Single source of truth for legal wording. Every payload that carries a signal
includes these strings, and the UI renders them next to every signal."""

SHORT = "For informational and educational purposes only. Not financial advice."

LONG = (
    "For informational and educational purposes only. Not financial advice. "
    "Nothing shown here is a recommendation, offer, or solicitation to buy, sell, or hold any "
    "instrument, and no output considers your objectives, finances, or risk tolerance. "
    "Signals are automated descriptions of chart conditions and can be wrong. Trading leveraged "
    "products such as forex, CFDs, and crypto carries a high risk of loss, including more than "
    "your deposit. Past or backtested performance does not indicate future results. "
    "Consult a licensed financial adviser before making any decision."
)

BACKTEST_NOTE = (
    "Backtested figures are hypothetical, use historical data, include only modelled costs, and "
    "do not predict future performance."
)
