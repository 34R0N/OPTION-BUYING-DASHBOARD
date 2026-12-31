from .custom import Custom
from .dhan import Dhan
from .kite import Kite
from .upstox import Upstox

REGISTRY = {c.slug: c for c in (Dhan, Upstox, Kite, Custom)}


def catalog() -> list[dict]:
    return [{"slug": c.slug, "name": c.name, "endpoint": c.default_endpoint, "oauth": c.oauth, "market": c.market,
             "help": c.help, "fields": [{"key": k, "label": l, "secret": s} for k, l, s in c.fields]}
            for c in REGISTRY.values()]
