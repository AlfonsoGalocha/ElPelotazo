"""Small JSON-serializable calibrators. Fitting is separate from application."""
from collections import defaultdict

import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.special import expit, logit
from sklearn.isotonic import IsotonicRegression

from backend.app.calibration_shadow.coherence import RESULT, family, partial, project, simplex

METHODS = ("platt", "beta", "temperature", "regularized_isotonic", "partial", "hierarchical")
ALPHAS = (0., .25, .5, .75, 1.)
EPS = 1e-6


def probability(xs):
    return np.clip(np.asarray(xs,dtype=float),EPS,1-EPS)


def logloss(y,p):
    return -y*np.log(probability(p))-(1-y)*np.log(1-probability(p))


def _binary_design(method,p):
    p=probability(p)
    if method=="beta":
        return np.column_stack((np.log(p),-np.log1p(-p),np.ones(len(p))))
    return np.column_stack((logit(p),np.ones(len(p))))


def _fit_binary(method,rows):
    x=_binary_design(method,[r["p"] for r in rows])
    y=np.array([r["y"] for r in rows],dtype=float)
    prior=np.r_[np.ones(x.shape[1]-1),0.]
    result=minimize(lambda coef: np.mean(np.logaddexp(0,x@coef)-y*(x@coef))+.02*np.sum((coef-prior)**2),
                    prior,bounds=[(0,None)]*(x.shape[1]-1)+[(None,None)])
    return result.x.tolist() if result.success else None


def fit(rows):
    """Fit only same-version observations supplied by the temporal protocol."""
    markets=defaultdict(list)
    families=defaultdict(list)
    results=defaultdict(dict)
    batches = defaultdict(list)
    for row in rows:
        batches[row["match_id"], row.get("prediction_batch", row["predicted_at"])].append(row)
    for batch in batches.values():
        probabilities = project({row["market"]: row["p"] for row in batch})
        for row in batch:
            market = row["market"]
            if market not in probabilities:
                continue
            row = dict(row, p=probabilities[market])
            group = family(market)
            markets[market].append(row)
            families[group].append(row)
            if market in RESULT:
                results[row["match_id"]][market] = row
    output={m:{} for m in METHODS if m!="partial"}
    for market,records in markets.items():
        if family(market)=="result" or len({r["match_id"] for r in records})<12 or len({r["y"] for r in records})<2:
            continue
        for method in ("platt","beta"):
            coef=_fit_binary(method,records)
            if coef is not None:
                output[method][market]=coef
        iso=IsotonicRegression(out_of_bounds="clip").fit([r["p"] for r in records],[r["y"] for r in records])
        output["regularized_isotonic"][market]=[iso.X_thresholds_.tolist(),iso.y_thresholds_.tolist()]
    for group,records in families.items():
        if group=="result" or len({r["match_id"] for r in records})<12 or len({r["y"] for r in records})<2:
            continue
        base=_fit_binary("platt",records)
        if base is None:
            continue
        for market in {r["market"] for r in records}:
            local=markets[market]
            logits=logit(probability([r["p"] for r in local]))*base[0]+base[1]
            y=np.array([r["y"] for r in local])
            offset=minimize_scalar(lambda d:np.sum(np.logaddexp(0,logits+d)-y*(logits+d))+12*d*d,
                                   bounds=(-3.,3.),method="bounded").x
            output["hierarchical"][market]=[base[0],base[1]+offset]
    triplets=[v for v in results.values() if all(m in v for m in RESULT) and sum(v[m]["y"] for m in RESULT)==1
              and len({v[m].get("prediction_batch",v[m]["predicted_at"]) for m in RESULT})==1]
    if len(triplets)>=12 and len({next(m for m in RESULT if v[m]["y"]) for v in triplets})==3:
        vectors=np.array([[v[m]["p"] for m in RESULT] for v in triplets])
        labels=np.array([[v[m]["y"] for m in RESULT] for v in triplets]).argmax(axis=1)
        def loss(temp):
            p=np.array([simplex(v,temp) for v in vectors])
            return -np.log(probability(p[np.arange(len(labels)),labels])).mean()+.02*np.log(temp)**2
        output["temperature"]["result"]=float(minimize_scalar(loss,bounds=(.6,2.),method="bounded").x)
    return output


def apply(original,method,parameters):
    """Return a coherent distribution and the markets whose family was fitted."""
    working=project(original)
    fitted=set()
    if method=="temperature" and "result" in parameters and all(m in working for m in RESULT):
        working.update(zip(RESULT,map(float,simplex([working[m] for m in RESULT],parameters["result"]))))
        fitted.update(m for m in working if family(m)=="result")
    elif method in ("platt","beta","hierarchical","regularized_isotonic"):
        for market,p in working.items():
            if market not in parameters:
                continue
            coeff=parameters[market]
            if method=="regularized_isotonic":
                updated=.5*p+.5*np.interp(p,*coeff)
            else:
                updated=expit((_binary_design(method,[p])@coeff)[0])
            working[market]=float(updated)
            fitted.add(market)
        if fitted:
            fitted.update(m for m in working if family(m) in {family(n) for n in fitted})
    return project(working),fitted


def apply_partial(original,method,parameters,alpha):
    if alpha==0:
        return partial(original,original,alpha),set()
    calibrated,fitted=apply(original,method,parameters)
    # Mixing an incoherent original would destroy the output contract.
    return partial(original,calibrated,alpha),fitted
