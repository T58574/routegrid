"""Currency conversion and crypto price tool."""

import logging
import re

import httpx

logger = logging.getLogger(__name__)

# Known crypto symbols → CoinGecko IDs
_CRYPTO_MAP = {
    "btc": "bitcoin",
    "eth": "ethereum",
    "sol": "solana",
    "bnb": "binancecoin",
    "xrp": "ripple",
    "ada": "cardano",
    "doge": "dogecoin",
    "dot": "polkadot",
    "matic": "matic-network",
    "avax": "avalanche-2",
    "link": "chainlink",
    "ton": "the-open-network",
    "ltc": "litecoin",
    "uni": "uniswap",
    "atom": "cosmos",
    "near": "near",
    "trx": "tron",
}


def _is_crypto(symbol: str) -> bool:
    return symbol.lower() in _CRYPTO_MAP


def _validate_currency(code: str) -> bool:
    """Validate currency code is alphabetic and 2-5 chars."""
    return bool(re.match(r'^[A-Za-z]{2,5}$', code))


async def get_exchange_rate(from_currency: str, to_currency: str, amount: float = 1.0) -> str:
    """Get exchange rate between two currencies or crypto."""
    if not _validate_currency(from_currency):
        return f"Invalid currency code: '{from_currency}'. Must be 2-5 letters (e.g. USD, BTC)"
    if not _validate_currency(to_currency):
        return f"Invalid currency code: '{to_currency}'. Must be 2-5 letters (e.g. RUB, ETH)"

    from_upper = from_currency.upper()
    to_upper = to_currency.upper()
    from_lower = from_currency.lower()
    to_lower = to_currency.lower()

    async with httpx.AsyncClient(timeout=10) as client:
        # Crypto path
        if _is_crypto(from_lower) or _is_crypto(to_lower):
            return await _crypto_rate(client, from_lower, to_lower, from_upper, to_upper, amount)

        # Fiat path
        return await _fiat_rate(client, from_lower, to_lower, from_upper, to_upper, amount)


async def _crypto_rate(
    client: httpx.AsyncClient,
    from_lower: str, to_lower: str,
    from_upper: str, to_upper: str,
    amount: float,
) -> str:
    crypto_id = _CRYPTO_MAP.get(from_lower)
    vs = to_lower

    if not crypto_id:
        # Maybe to_currency is crypto
        crypto_id = _CRYPTO_MAP.get(to_lower)
        vs = from_lower
        if not crypto_id:
            return f"Unknown cryptocurrency: {from_upper} or {to_upper}"

    url = f"https://api.coingecko.com/api/v3/simple/price?ids={crypto_id}&vs_currencies={vs}"
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPStatusError as e:
        return f"CoinGecko API error (HTTP {e.response.status_code}): failed to get rate {from_upper}/{to_upper}"
    except httpx.RequestError as e:
        return f"CoinGecko network error: {e}"

    price_data = data.get(crypto_id, {})
    rate = price_data.get(vs)
    if rate is None:
        return f"Failed to get exchange rate {from_upper}/{to_upper}"

    if _CRYPTO_MAP.get(from_lower):
        result = amount * rate
        return f"{amount} {from_upper} = {result:,.2f} {to_upper}"
    else:
        result = amount / rate if rate != 0 else 0
        return f"{amount} {from_upper} = {result:,.6f} {to_upper}"


async def _fiat_rate(
    client: httpx.AsyncClient,
    from_lower: str, to_lower: str,
    from_upper: str, to_upper: str,
    amount: float,
) -> str:
    url = f"https://open.er-api.com/v6/latest/{from_upper}"
    try:
        resp = await client.get(url)
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPStatusError as e:
        return f"Exchange rate API error (HTTP {e.response.status_code}): failed to get rate for {from_upper}"
    except httpx.RequestError as e:
        return f"Exchange rate network error: {e}"

    if data.get("result") != "success":
        return f"API error: failed to get rates for {from_upper}"

    rates = data.get("rates", {})
    rate = rates.get(to_upper)
    if rate is None:
        return f"Currency '{to_upper}' not found"

    result = amount * rate
    if amount == 1.0:
        return f"1 {from_upper} = {result:,.4f} {to_upper}"
    return f"{amount:,.2f} {from_upper} = {result:,.2f} {to_upper}"


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "get_exchange_rate",
            "description": (
                "Get exchange rate between two currencies or cryptocurrencies. "
                "Supports fiat (USD, EUR, RUB, etc.) and crypto (BTC, ETH, SOL, etc.). "
                "Automatically detects whether to use fiat or crypto API."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "from_currency": {
                        "type": "string",
                        "description": "Source currency code (e.g. 'USD', 'BTC', 'EUR')",
                    },
                    "to_currency": {
                        "type": "string",
                        "description": "Target currency code (e.g. 'RUB', 'USD', 'ETH')",
                    },
                    "amount": {
                        "type": "number",
                        "description": "Amount to convert (1.0 by default)",
                    },
                },
                "required": ["from_currency", "to_currency"],
            },
            "func": get_exchange_rate,
        },
    ]
