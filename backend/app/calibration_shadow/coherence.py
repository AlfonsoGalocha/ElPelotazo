"""Probability projection and settlement for the experimental layer."""
from collections import defaultdict
from decimal import Decimal
import re

import numpy as np
from sklearn.isotonic import IsotonicRegression

RESULT = ("home_win", "draw", "away_win")
DOUBLE_CHANCE = {"double_chance_1x": (0, 1), "double_chance_x2": (1, 2), "double_chance_12": (0, 2)}
TOTAL = re.compile(r"^(?:(?P<family>corners|home_team|away_team)_)?(?P<side>over|under)_(?P<line>\d+(?:_\d+)?)$")
COMPLEMENT = ("btts", "btts_no")


def total_contract(market):
    match = TOTAL.fullmatch(market)
    if not match:
        return None
    return match["family"] or "goals", match["side"], Decimal(match["line"].replace("_", "."))


def family(market):
    if market in RESULT or market in DOUBLE_CHANCE:
        return "result"
    contract = total_contract(market)
    if contract:
        return contract[0]
    return "btts" if market in COMPLEMENT else market


def bernoulli(market):
    contract = total_contract(market)
    return (contract is None and not market.startswith(("asian_", "handicap_"))) or (
        contract is not None and contract[2] % 1 == Decimal(".5"))


def simplex(values, temperature=1.):
    vector = np.array(values, dtype=float)
    if (not np.isfinite(vector).all() or np.any(vector < 0) or not np.any(vector > 0) or temperature <= 0):
        raise ValueError("Invalid 1X2 distribution")
    scaled = (vector/vector.max())**(1/temperature)
    return scaled/scaled.sum()


def project(probabilities):
    """Project complete groups together. Keep unsupported contracts out of scalar calibration."""
    out = {market:float(p) for market,p in probabilities.items() if bernoulli(market)}
    if any(not np.isfinite(p) or not 0 <= p <= 1 for p in out.values()):
        raise ValueError("Probability outside [0, 1]")
    if all(market in out for market in RESULT):
        result = simplex([out[market] for market in RESULT])
        out.update(zip(RESULT, map(float,result)))
        out.update({market:float(result[a]+result[b]) for market,(a,b) in DOUBLE_CHANCE.items() if market in out})
    else:
        for market in DOUBLE_CHANCE:
            out.pop(market,None)
    if all(m in out for m in COMPLEMENT):
        yes,no = COMPLEMENT
        p = (out[yes]+1-out[no])/2
        out[yes],out[no] = p,1-p
    totals = defaultdict(lambda:defaultdict(dict))
    for market,value in out.items():
        spec = total_contract(market)
        if spec:
            name,side,line = spec
            totals[name][line][side] = (market,value)
    for lines in totals.values():
        ordered=sorted(lines)
        signals=[[p if side=="over" else 1-p for side,(_,p) in lines[line].items()] for line in ordered]
        projected=IsotonicRegression(increasing=False).fit_transform(
            np.arange(len(ordered)), [sum(x)/len(x) for x in signals], sample_weight=[len(x) for x in signals])
        for line,value in zip(ordered,projected):
            for side,(market,_) in lines[line].items():
                out[market]=float(value if side=="over" else 1-value)
    return out


def partial(original, calibrated, alpha):
    if not 0 <= alpha <= 1:
        raise ValueError("Alpha outside [0, 1]")
    if alpha == 0:
        return dict(original)
    if calibrated.keys() != original.keys() or any(
        abs(original[m]-v)>1e-10 for m,v in project(original).items()
    ):
        raise ValueError("A coherent partial blend requires a coherent original distribution")
    return {m:(1-alpha)*p+alpha*calibrated[m] for m,p in original.items()}


def asian_result(total, line, side):
    """Outcome of one whole, half or quarter total line as a fraction of stake."""
    cut = Decimal(str(line))
    if not cut.is_finite() or cut < 0 or cut % Decimal(".25") or int(total) != total or total < 0 or side not in ("over","under"):
        raise ValueError("Invalid Asian total")
    total = int(total)
    lines = (cut-Decimal(".25"),cut+Decimal(".25")) if cut % Decimal(".5") else (cut,)
    signs = [((total > boundary)-(total < boundary))*(1 if side=="over" else -1) for boundary in lines]
    return sum(signs)/len(signs)


def asian_distribution(count_probabilities, line, side):
    """Convert a count PMF into win, half win, push, half loss and loss probabilities."""
    values = np.asarray(count_probabilities,dtype=float)
    if values.ndim!=1 or not np.isfinite(values).all() or np.any(values<0) or not np.isclose(values.sum(),1):
        raise ValueError("A normalized count distribution is required")
    result=dict.fromkeys(("lost","half_lost","push","half_won","won"),0.)
    for count,p in enumerate(values):
        key={-1:"lost",-.5:"half_lost",0:"push",.5:"half_won",1:"won"}[asian_result(count,line,side)]
        result[key]+=float(p)
    return result
