"""Market discovery plus an explicitly unverified, display-only offline shortlist."""

# This is NOT a claim that either exchange lists these assets.
OFFLINE_COINS = {
    "BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana",
    "BNB": "BNB", "XRP": "XRP", "ADA": "Cardano", "DOGE": "Dogecoin",
    "TRX": "TRON", "AVAX": "Avalanche", "LINK": "Chainlink",
    "DOT": "Polkadot", "LTC": "Litecoin", "BCH": "Bitcoin Cash",
    "XLM": "Stellar", "HBAR": "Hedera", "SUI": "Sui", "TON": "Toncoin",
    "SHIB": "Shiba Inu", "PEPE": "Pepe", "BONK": "Bonk", "WIF": "dogwifhat",
    "FLOKI": "Floki", "UNI": "Uniswap", "AAVE": "Aave", "MKR": "Maker",
    "SKY": "Sky", "CRV": "Curve", "LDO": "Lido", "COMP": "Compound",
    "SNX": "Synthetix", "SUSHI": "Sushi", "CAKE": "PancakeSwap",
    "JUP": "Jupiter", "RAY": "Raydium", "PENDLE": "Pendle", "ENA": "Ethena",
    "ARB": "Arbitrum", "OP": "Optimism", "POL": "Polygon", "STRK": "Starknet",
    "ZK": "ZKsync", "APT": "Aptos", "SEI": "Sei", "NEAR": "NEAR Protocol",
    "ATOM": "Cosmos", "INJ": "Injective", "TIA": "Celestia", "ALGO": "Algorand",
    "ICP": "Internet Computer", "FIL": "Filecoin", "AR": "Arweave",
    "GRT": "The Graph", "RENDER": "Render", "FET": "Artificial Superintelligence Alliance",
    "TAO": "Bittensor", "WLD": "World", "IMX": "Immutable", "GALA": "Gala",
    "SAND": "The Sandbox", "MANA": "Decentraland", "AXS": "Axie Infinity",
    "CHZ": "Chiliz", "FLOW": "Flow", "ENS": "Ethereum Name Service",
    "ETC": "Ethereum Classic", "XMR": "Monero", "ZEC": "Zcash", "DASH": "Dash",
    "XEC": "eCash", "VET": "VeChain", "THETA": "Theta Network",
    "QNT": "Quant", "RUNE": "THORChain", "KAS": "Kaspa", "STX": "Stacks",
    "ORDI": "ORDI", "BTT": "BitTorrent", "IOTA": "IOTA", "XTZ": "Tezos",
    "EOS": "EOS", "NEO": "Neo", "KAVA": "Kava", "EGLD": "MultiversX",
    "USDC": "USD Coin", "DAI": "Dai", "FDUSD": "First Digital USD",
}

def sort_symbols(symbols):
    priority = {"BTC": 0, "ETH": 1, "SOL": 2}
    return sorted(symbols, key=lambda s: (priority.get(s.split("/")[0], 3), s))

def quote_for(exchange):
    return "USD" if exchange == "coinbase" else "USDT"

def supported_symbols(markets, quote="USDT"):
    """Never include derivatives, inactive or market-order-disabled pairs."""
    return sort_symbols({
        m["symbol"] for m in markets.values()
        if m.get("spot") is True and m.get("active") is True
        and m.get("quote") == quote and m.get("base") != quote
        and m.get("symbol") and not m.get("contract")
        and not any((m.get("info") or {}).get(flag) is True for flag in
                    ("trading_disabled", "cancel_only", "limit_only", "post_only", "auction_mode", "view_only"))
    })

def display_name(symbol):
    name = OFFLINE_COINS.get(symbol.split("/")[0])
    return f"{symbol} · {name}" if name else symbol
