"""Any other broker with a JSON REST API. Paths and the auth header come from the connection's options."""
from .base import Broker, BrokerError, num

ALIASES = {
    "symbol": ("tradingsymbol", "trading_symbol", "tradingSymbol", "symbol"),
    "qty": ("netQty", "netqty", "net_quantity", "quantity", "qty", "totalQty"),
    "avg": ("average_price", "averagePrice", "avgCostPrice", "avgnetprice", "buyAvg", "avg"),
    "ltp": ("last_price", "lastPrice", "lastTradedPrice", "ltp"),
    "realized": ("realised", "realized", "realizedProfit"),
    "unrealized": ("unrealised", "unrealized", "unrealizedProfit"),
    "id": ("order_id", "orderId", "orderid", "id"), "side": ("transaction_type", "transactionType", "side"),
    "status": ("status", "orderStatus", "order_status"), "price": ("average_price", "averagePrice", "price"),
    "type": ("order_type", "orderType", "ordertype"), "ts": ("order_timestamp", "createTime", "updatetime", "timestamp"),
    "product": ("product", "productType", "producttype"),
    "balance": ("opening_balance", "sodLimit", "balance", "net"),
    "margin": ("available_margin", "availableMargin", "availablecash", "availableBalance", "available", "net"),
    "used": ("used_margin", "utilizedAmount", "utiliseddebits"),
}
TEXT = {"symbol", "id", "side", "status", "type", "ts", "product"}


def pick(row: dict, key: str):
    v = next((row[a] for a in ALIASES[key] if row.get(a) not in (None, "")), None)
    return (str(v) if v is not None else None) if key in TEXT else num(v)


class Custom(Broker):
    slug, name = "custom", "Other broker (REST)"
    fields = [("api_key", "API key", True), ("api_secret", "API secret", True), ("access_token", "Access token", True)]
    help = ("For a broker without a built-in adapter. Give its base URL and the path of each read-only call. "
            "Account data only: it cannot be the market data source.")

    def headers(self):
        h = self.options.get("auth_header") or "Authorization"
        fmt = self.options.get("auth_format") or "Bearer {access_token}"
        for k in ("api_key", "api_secret", "access_token"):
            fmt = fmt.replace("{" + k + "}", self.creds.get(k, ""))
        out = {h: fmt, "Accept": "application/json"}
        if self.options.get("key_header") and self.creds.get("api_key"):
            out[self.options["key_header"]] = self.creds["api_key"]
        return out

    async def _get(self, name):
        path = self.options.get(name + "_path")
        if not path:
            raise BrokerError(f"No path is set for {name}")
        if not path.startswith("/"):
            raise BrokerError(f"The {name} path must start with /")
        d = await self.call("GET", path)
        return d["data"] if isinstance(d, dict) and "data" in d else d

    async def _rows(self, name, keys):
        d = await self._get(name)
        if isinstance(d, dict):
            d = next((v for v in d.values() if isinstance(v, list)), [])
        return [{k: pick(r, k) for k in keys} for r in d or []]

    async def test(self):
        await self.funds()
        return "Funds call answered"

    async def funds(self):
        d = await self._get("funds")
        d = d[0] if isinstance(d, list) and d else d
        return {k: pick(d, k) for k in ("balance", "margin", "used")}

    async def positions(self): return await self._rows("positions", ("symbol", "qty", "product", "avg", "ltp", "realized", "unrealized"))
    async def orders(self): return await self._rows("orders", ("id", "ts", "symbol", "side", "qty", "type", "price", "status"))
    async def holdings(self): return await self._rows("holdings", ("symbol", "qty", "avg", "ltp"))
