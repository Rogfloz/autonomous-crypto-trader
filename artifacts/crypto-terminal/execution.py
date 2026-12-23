"""Exchange-aware sizing and permission checks. No orders on import."""
import math
import os
import uuid
import ccxt
from catalog import quote_for, supported_symbols

EXCHANGES = ("coinbase", "binance", "bybit")

def private_client(exchange):
    if exchange not in EXCHANGES:
        raise ValueError("Unsupported exchange")
    prefix = exchange.upper()
    key = os.getenv(prefix + "_API_KEY")
    secret = os.getenv(prefix + "_API_SECRET")
    if not key or not secret:
        raise ValueError("Exchange credentials are missing from secure environment storage")
    if exchange == "coinbase":
        secret = secret.replace("\\n", "\n")
    return getattr(ccxt, exchange)({
        "apiKey": key, "secret": secret, "enableRateLimit": True, "timeout": 12000,
        "options": {"defaultType": "spot"},
    })

def validate_account(client, require_trade=True):
    """Read-only. Fail closed when the key can transfer funds or cannot trade."""
    if client.id == "coinbase":
        permissions = client.v3PrivateGetBrokerageKeyPermissions()
        if permissions.get("can_view") is not True:
            raise ValueError("Coinbase View permission required")
        if require_trade and permissions.get("can_trade") is not True:
            raise ValueError("Coinbase Trade permission required")
        if permissions.get("can_transfer") is not False:
            raise ValueError("Disable Coinbase Transfer permission before using this runner")
    return client.fetch_balance()

def plan_order(client, symbol, side, price, budget, balances, position=None):
    """Always size against the actual quote balance, respecting exchange limits."""
    if symbol not in supported_symbols(client.markets, quote_for(client.id)):
        raise ValueError("Market is not eligible for spot market orders")
    if side not in ("buy", "sell") or not math.isfinite(price) or price <= 0:
        raise ValueError("Invalid side or quote")
    market = client.market(symbol)
    base, quote = market["base"], market["quote"]
    params = {"clientOrderId": str(uuid.uuid4())}
    if client.id == "coinbase":
        # This CCXT version drops clientOrderId; Coinbase accepts its native key.
        params["client_order_id"] = params["clientOrderId"]
    cost = None
    if side == "buy":
        if not math.isfinite(budget) or not 10 <= budget <= 1000:
            raise ValueError("Budget must be between 10 and 1000 quote units")
        free = float(balances.get("free", {}).get(quote) or 0)
        if not math.isfinite(free) or free <= 0:
            raise ValueError("No spendable quote balance")
        cost = float(client.cost_to_precision(symbol, min(budget, free * 0.95)))
        amount = float(client.amount_to_precision(symbol, cost / price))
        if client.id == "coinbase":
            # CCXT Coinbase spot market buys require quote_size, not base_size.
            params["cost"] = cost
    else:
        if not position or position.get("quantity", 0) <= 0:
            raise ValueError("No bot-owned position to sell")
        free = float(balances.get("free", {}).get(base) or 0)
        amount = float(client.amount_to_precision(symbol, min(float(position["quantity"]), free)))
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Amount rounds to zero or is invalid")
    notional = cost if cost is not None else amount * price
    for label, value in (("amount", amount), ("cost", notional)):
        limits = market.get("limits", {}).get(label) or {}
        if limits.get("min") is not None and value < float(limits["min"]):
            raise ValueError("Order is below the exchange minimum")
        if limits.get("max") is not None and value > float(limits["max"]):
            raise ValueError("Order exceeds the exchange maximum")
    return dict(symbol=symbol, type="market", side=side, amount=amount,
                price=price, params=params)

def preview_coinbase(client, plan):
    if client.id != "coinbase":
        raise ValueError("Order previews are only implemented for Coinbase")
    # CCXT's create_order(preview=True) discards the preview payload in this
    # version. Use its authenticated raw endpoint, preserving preview errors.
    size = ({"quote_size": client.cost_to_precision(plan["symbol"], plan["params"]["cost"])}
            if plan["side"] == "buy" else
            {"base_size": client.amount_to_precision(plan["symbol"], plan["amount"])})
    info = client.v3PrivatePostBrokerageOrdersPreview({
        "product_id": client.market(plan["symbol"])["id"],
        "side": plan["side"].upper(),
        "order_configuration": {"market_market_ioc": size},
    })
    if info.get("errs") or info.get("error_response"):
        raise ValueError("Coinbase rejected the preview; check balance, eligibility and order limits")
    if not info.get("preview_id"):
        raise ValueError("Coinbase returned no valid preview ID")
    return info
