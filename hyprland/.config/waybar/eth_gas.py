#!/usr/bin/env python3
"""Waybar custom module: Ethereum gas (Gwei) and ETH price (Pwei/$ or USD).

Prints JSON for Waybar when both gas and price APIs are reachable.
Prints nothing and exits cleanly when offline or all sources fail,
so Waybar automatically hides the widget.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SOURCES_FILE = Path(__file__).resolve().parent / "eth_gas_sources.json"
CACHE_FILE = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "waybar_eth_gas_cache.json"
USER_AGENT = "waybar-eth-gas/1.0"
WEI_PER_GWEI = 1_000_000_000
PWEI_PER_ETH = 1_000


def load_config() -> dict:
    """Load API sources and display settings from eth_gas_sources.json."""
    with SOURCES_FILE.open("r", encoding="utf-8") as f:
        return json.load(f)


def http_json(url: str, timeout: float, payload: dict | None = None) -> dict:
    """Perform a GET or JSON POST request and return parsed JSON."""
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        return json.loads(resp.read().decode("utf-8"))


def fetch_gas_gwei(rpc_urls: list[str], timeout: float) -> tuple[float, str] | None:
    """Query Ethereum JSON-RPC endpoints in order for eth_gasPrice."""
    payload = {"jsonrpc": "2.0", "method": "eth_gasPrice", "params": [], "id": 1}
    for url in rpc_urls:
        try:
            data = http_json(url, timeout, payload=payload)
            hex_wei = data.get("result")
            if isinstance(hex_wei, str) and hex_wei.startswith("0x"):
                wei = int(hex_wei, 16)
                return wei / WEI_PER_GWEI, url
        except Exception:
            continue
    return None


def parse_price_usd(api_type: str, data: dict) -> float | None:
    """Extract ETH/USD price from supported API response formats."""
    if api_type == "binance":
        return float(data["price"])
    if api_type == "okx":
        return float(data["data"][0]["last"])
    if api_type == "bybit":
        return float(data["result"]["list"][0]["lastPrice"])
    if api_type == "kraken":
        return float(data["result"]["XETHZUSD"]["c"][0])
    if api_type == "coingecko":
        return float(data["ethereum"]["usd"])
    if api_type == "coinbase":
        return float(data["data"]["amount"])
    if api_type == "cryptocompare":
        return float(data["USD"])
    return None


def fetch_eth_usd(price_apis: list[dict], timeout: float) -> tuple[float, str] | None:
    """Query configured price APIs in order for ETH/USD."""
    for entry in price_apis:
        url = entry.get("url", "")
        api_type = entry.get("type", "")
        if not url or not api_type:
            continue
        try:
            data = http_json(url, timeout)
            price = parse_price_usd(api_type, data)
            if price and price > 0:
                return price, api_type
        except Exception:
            continue
    return None


def format_price(eth_usd: float, mode: str) -> str:
    """Format ETH price according to configured price_mode."""
    usd_per_pwei = eth_usd / PWEI_PER_ETH
    pwei_per_usd = PWEI_PER_ETH / eth_usd

    if mode == "usd_per_pwei":
        return f"${usd_per_pwei:.2f}/Pwei"
    if mode == "eth_usd":
        return f"${eth_usd:,.0f}"
    return f"{pwei_per_usd:.2f} Pwei/$"


def read_fresh_cache(min_interval: float) -> dict | None:
    """Return cached output if it is newer than min_interval seconds."""
    if min_interval <= 0 or not CACHE_FILE.exists():
        return None
    try:
        cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        if time.time() - float(cached.get("ts", 0)) < min_interval:
            output = cached.get("output")
            if isinstance(output, dict) and "text" in output:
                return output
    except Exception:
        pass
    return None


def write_cache(output: dict) -> None:
    """Persist the latest output with current timestamp."""
    try:
        CACHE_FILE.write_text(
            json.dumps({"ts": time.time(), "output": output}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def clear_cache() -> None:
    """Remove stale cache when sources are unreachable."""
    try:
        CACHE_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def main() -> int:
    try:
        cfg = load_config()
    except Exception:
        return 0

    min_interval = float(cfg.get("min_update_interval_seconds", 10))
    cached_output = read_fresh_cache(min_interval)
    if cached_output is not None:
        print(json.dumps(cached_output, ensure_ascii=False))
        return 0

    timeout = float(cfg.get("timeout_seconds", 3))
    gas_res = fetch_gas_gwei(cfg.get("gas_rpc_urls", []), timeout)
    if gas_res is None:
        clear_cache()
        return 0

    price_res = fetch_eth_usd(cfg.get("price_apis", []), timeout)
    if price_res is None:
        clear_cache()
        return 0

    gas_gwei, gas_src = gas_res
    eth_usd, price_src = price_res
    price_str = format_price(eth_usd, cfg.get("price_mode", "pwei_per_usd"))

    usd_per_pwei = eth_usd / PWEI_PER_ETH
    pwei_per_usd = PWEI_PER_ETH / eth_usd

    tooltip = "\n".join([
        f"Gas: {gas_gwei:.2f} Gwei ({gas_src})",
        f"1 ETH = ${eth_usd:,.2f} ({price_src})",
        f"1 Pwei = ${usd_per_pwei:.4f}",
        f"$1 = {pwei_per_usd:.4f} Pwei",
    ])

    output = {
        "text": f"⛽ {gas_gwei:.1f} Gwei · {price_str}",
        "tooltip": tooltip,
    }
    write_cache(output)
    print(json.dumps(output, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
