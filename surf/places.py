"""Drive times from towns to beaches, for the page's 'Leaving from' list. The alerts don't use these."""
import math

from .config import NAMES, load


def drives():
    """[{name, lat, lon, minutes: [one for each beach]}], by the quickest way along the legs in config/places.json,
    rounded up to 5 minutes because they are estimates."""
    c = load("places")
    towns = [p["name"] for p in c["places"]]
    far = {(a, b): 0 if a == b else float("inf") for a in towns for b in towns}
    for a, b, m in c["legs"]:
        far[a, b] = far[b, a] = m
    for k in towns:
        for a in towns:
            for b in towns:
                far[a, b] = min(far[a, b], far[a, k] + far[k, b])
    return [{**p, "minutes": [5 * math.ceil(min(far[p["name"], t] + m for t, m in c["beaches"][n].items()) / 5) for n in NAMES]} for p in c["places"]]
