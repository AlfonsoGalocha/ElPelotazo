"""Lazy correlation rows over deduplicated observed configurations."""
from functools import lru_cache

from scipy.stats import pearsonr


def packed(series):
    groups = {}
    for config, events in sorted(series.items()):
        label, initial, observations = events
        if not observations:
            continue
        vector = tuple((key, *row) for key, row in sorted(observations.items()))
        # Different bankrolls must not be collapsed when exposure is normalised.
        identity = initial, vector
        group = groups.setdefault(identity, dict(id=str(config), label=label, initial=initial, configs=0, events=vector))
        group["configs"] += 1
    return list(groups.values())


def correlation(x, y):
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return None
    return float(pearsonr(x, y).statistic)


def compare(a, b):
    first = {row[0]: row[1:] for row in a["events"]}
    second = {row[0]: row[1:] for row in b["events"]}
    keys = sorted(first.keys() & second.keys())
    realised = [key for key in keys if first[key][0] is not None and second[key][0] is not None]
    returns = correlation([first[key][0]/a["initial"] for key in realised],
                          [second[key][0]/b["initial"] for key in realised])
    exposure = correlation([first[key][1]/a["initial"] for key in keys],
                           [second[key][1]/b["initial"] for key in keys])
    return dict(id=b["id"], label=b["label"], configs=b["configs"], shared=len(keys), shared_settled=len(realised),
                dates=len({first[key][2][:10] for key in keys}), selections=len(keys)/len(first.keys() | second.keys()),
                returns=returns, exposure=exposure)


@lru_cache(maxsize=32)
def _order(revision, anchor, vectors):
    first = next((v for v in vectors if v[0] == anchor), None)
    if first is None:
        return ()
    def as_group(v):
        return dict(zip(("id", "label", "configs", "initial", "events"), v))
    return tuple(sorted((compare(as_group(first), as_group(v)) for v in vectors if v[0] != anchor),
                        key=lambda r: (-r["selections"], -r["shared"], r["id"])))


def page(revision, groups, anchor, offset, limit):
    options = [{k: v for k,v in g.items() if k != "events"} for g in groups]
    if not groups:
        return dict(anchor=None, options=[], rows=[], total=0)
    anchor = anchor or max(groups, key=lambda g: (len(g["events"]), g["configs"]))["id"]
    vectors = tuple((g["id"], g["label"], g["configs"], g["initial"], tuple(tuple(r) for r in g["events"])) for g in groups)
    rows = _order(revision, anchor, vectors)
    return dict(anchor=anchor, options=options, total=len(rows), rows=rows[offset:offset+limit])
