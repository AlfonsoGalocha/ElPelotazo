"""Chronological research protocol. An accepted diagnostic is never a promotion."""
from collections import defaultdict
from datetime import datetime
import hashlib
import json
from zoneinfo import ZoneInfo
from datetime import timezone

import numpy as np
from sklearn.metrics import roc_auc_score

from backend.app.calibration_shadow.coherence import family, project
from backend.app.calibration_shadow.estimators import ALPHAS, METHODS, apply, apply_partial, fit, logloss

LEGACY_UNVERIFIED = {176,185,186,187}
MADRID=ZoneInfo("Europe/Madrid")
REVISION="calibration-shadow-v1"
MIN_FIT_MATCHES=12
MIN_EVALUATION_MATCHES=8


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def day(value):
    return as_utc(value).astimezone(MADRID).date().isoformat()


def at(value):
    return as_utc(datetime.fromisoformat(value.replace("Z","+00:00"))).replace(tzinfo=None)


def digest(payload):
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def metrics(rows):
    if not rows:
        return None
    y=np.array([r["y"] for r in rows])
    p=np.array([r["forecast"] for r in rows])
    bins=np.minimum(9,(p*10).astype(int))
    ece=sum(abs((p[bins==b]-y[bins==b]).sum()) for b in set(bins))/len(p)
    high=p>=.75
    return dict(n=len(rows),matches=len({r["match_id"] for r in rows}),days=len({r["day"] for r in rows}),
                brier=float(np.mean((p-y)**2)),log_loss=float(np.mean(logloss(y,p))),
                ece=float(ece),auc=float(roc_auc_score(y,p)) if len(set(y))==2 else None,
                high_count=int(high.sum()),high_predicted=float(p[high].mean()) if high.any() else None,
                high_observed=float(y[high].mean()) if high.any() else None)


def paired_block_interval(rows, unit):
    blocks=defaultdict(list)
    for row in rows:
        diff=(row["forecast"]-row["y"])**2-(row["p"]-row["y"])**2
        blocks[row[unit]].append(diff)
    if len(blocks)<4:
        return None
    counts=np.array([len(x) for x in blocks.values()])
    totals=np.array([sum(x) for x in blocks.values()])
    index=np.random.default_rng(42).integers(len(counts),size=(1000,len(counts)))
    return np.quantile(totals[index].sum(axis=1)/counts[index].sum(axis=1),[.025,.975]).tolist()


def compare(rows):
    if not rows:
        return None
    dates={r["day"] for r in rows}
    best=max(dates,key=lambda d:sum((r["p"]-r["y"])**2-(r["forecast"]-r["y"])**2 for r in rows if r["day"]==d))
    return dict(candidate=metrics(rows),original=metrics([dict(r,forecast=r["p"]) for r in rows]),
                brier_interval_day=paired_block_interval(rows,"day"),brier_interval_match=paired_block_interval(rows,"match_id"),
                without_best_day=metrics([r for r in rows if r["day"]!=best]),
                original_without_best_day=metrics([dict(r,forecast=r["p"]) for r in rows if r["day"]!=best]))


def evaluate(rows,params,partial_by_family=None):
    fixtures=defaultdict(list)
    outputs=defaultdict(lambda:defaultdict(list))
    for row in rows:
        fixtures[row["match_id"],row.get("prediction_batch",row["predicted_at"])].append(row)
    for candidates in fixtures.values():
        probabilities={r["market"]:r["p"] for r in candidates}
        for method in (*METHODS, "coherence_only"):
            if method=="coherence_only":
                projected=project(probabilities)
                fitted=set(projected)
            elif method=="partial":
                projected={}
                for group,choice in (partial_by_family or {}).items():
                    original={m:p for m,p in probabilities.items() if family(m)==group}
                    if not original:
                        continue
                    try:
                        result,_=apply_partial(original,choice["method"],params.get(choice["method"],{}),choice["alpha"])
                    except ValueError:
                        continue
                    projected.update(result)
                fitted=set(projected)
            else:
                projected,fitted=apply(probabilities,method,params[method])
            for row in candidates:
                market=row["market"]
                if market in fitted and market in projected:
                    outputs[method][family(market)].append(dict(row,forecast=projected[market]))
    return outputs


def local_midnight(date):
    return datetime.fromisoformat(date).replace(tzinfo=MADRID).astimezone(timezone.utc).replace(tzinfo=None)


def choose_partial(validation,params):
    """Select family/alpha on validation Brier and Log Loss, never on P&L."""
    candidates=evaluate(validation,params)
    best={}
    for method,groups in candidates.items():
        if method=="coherence_only":
            continue
        for group,rows in groups.items():
            baseline=metrics([dict(r,forecast=r["p"]) for r in rows])
            if baseline["matches"]<MIN_EVALUATION_MATCHES:
                continue
            # Verify eligibility of the coherent Original on the same fixtures.
            for alpha in ALPHAS[1:]:
                choice={group:dict(method=method,alpha=alpha)}
                blends=evaluate(validation,params,choice)["partial"].get(group,[])
                if not blends or len({r["match_id"] for r in blends})<MIN_EVALUATION_MATCHES:
                    continue
                a=metrics(blends)
                b=metrics([dict(r,forecast=r["p"]) for r in blends])
                diff=(a["brier"]-b["brier"],a["log_loss"]-b["log_loss"])
                if diff[0]<0 and diff[1]<0 and (group not in best or diff<best[group]["delta"]):
                    best[group]=dict(method=method,alpha=alpha,delta=diff)
    return best


def train_and_evaluate(rows, as_of):
    """Fit once, tune partial later, report a strictly later untouched block and walk-forward."""
    rows=[row for row in rows if at(row["settled_at"])<as_of and at(row["predicted_at"])<at(row["kickoff"])]
    days=sorted({r["day"] for r in rows})
    if len(days)<5:
        return None
    validation_day=days[max(1,len(days)//2)]
    test_day=days[min(len(days)-1,max(days.index(validation_day)+1,3*len(days)//4))]
    fit_rows=[r for r in rows if r["day"]<validation_day and at(r["settled_at"])<local_midnight(validation_day)]
    validation=[r for r in rows if validation_day<=r["day"]<test_day and at(r["settled_at"])<local_midnight(test_day)]
    test=[r for r in rows if r["day"]>=test_day]
    if len({r["match_id"] for r in fit_rows})<MIN_FIT_MATCHES or not validation or not test:
        return None
    ids=lambda block: sorted({r["match_id"] for r in block})
    if len(set(ids(fit_rows)+ids(validation)+ids(test)))!=sum(len(ids(x)) for x in (fit_rows,validation,test)):
        raise ValueError("A match crosses temporal partitions")
    params=fit(fit_rows)
    if not any(params.values()):
        return None
    alpha=choose_partial(validation,params)
    final=evaluate(test,params,alpha)
    walk=[]
    for current in days[days.index(validation_day):days.index(test_day)]:
        past=[r for r in rows if r["day"]<current and at(r["settled_at"])<local_midnight(current)]
        if len(ids(past))<MIN_FIT_MATCHES:
            continue
        forecasts=evaluate([r for r in rows if r["day"]==current],fit(past))
        walk.append(dict(day=current,fit_match_ids=ids(past),latest_result=max(r["settled_at"] for r in past),
                         metrics={m:{f:compare(v) for f,v in groups.items()} for m,groups in forecasts.items()}))
    comparison={m:{f:compare(v) for f,v in g.items()} for m,g in final.items()}
    for groups in comparison.values():
        for finding in groups.values():
            a,b=finding["candidate"],finding["original"]
            interval=finding["brier_interval_day"]
            tail,tail_base=finding["without_best_day"],finding["original_without_best_day"]
            finding["suggested_for_review"]=bool(a["matches"]>=MIN_EVALUATION_MATCHES and interval
                and interval[1]<0 and a["log_loss"]<b["log_loss"] and tail and tail["brier"]<tail_base["brier"])
    return dict(revision=REVISION,parameters=params,partial=alpha,validation_start=validation_day,test_start=test_day,
                fit_match_ids=ids(fit_rows),validation_match_ids=ids(validation),test_match_ids=ids(test),
                eligible_prediction_ids={key:sorted({r["prediction_id"] for r in block})
                                         for key,block in (("fit",fit_rows),("validation",validation),("test",test))},
                fit_first_prediction=min(r["predicted_at"] for r in fit_rows),fit_last_prediction=max(r["predicted_at"] for r in fit_rows),
                fit_latest_result=max(r["settled_at"] for r in fit_rows),latest_result=max(r["settled_at"] for r in rows),
                market_families={group:sorted({r["market"] for r in rows if family(r["market"])==group})
                                 for group in {family(r["market"]) for r in rows}},
                final=comparison,walk_forward=walk)
