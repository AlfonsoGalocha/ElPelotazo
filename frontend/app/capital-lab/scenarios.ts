"use client";

import {useEffect, useState} from "react";
import {reportQuery, type CapitalReport, type ComparisonRow, type Search, type View} from "./dashboard";

export type Scenario = {strategy: string; method: string; band: string};
type Result = Pick<CapitalReport, "summary" | "chart_curve" | "chart_clock" | "needs_freeze"> & {
  comparison?: {rows: ComparisonRow[]};
  comparison_curves?: Record<string, NonNullable<CapitalReport["chart_curve"]>>;
  probability_of_loss?: number;
};

type RequestEntry = {
  controller: AbortController;
  promise: Promise<Result>;
  subscribers: number;
};

const cache = new Map<string, {result: Result; points: number}>();
const chartPointBudget = 24_000;
let cachedPoints = 0;

function remember(key: string, result: Result) {
  const points = (result.chart_curve?.length ?? 0) +
    Object.values(result.comparison_curves ?? {}).reduce((total, curve) => total + curve.length, 0);
  cachedPoints -= cache.get(key)?.points ?? 0;
  cache.delete(key);
  if (points > chartPointBudget) return;
  cache.set(key, {result, points});
  cachedPoints += points;
  while (cache.size > 64 || cachedPoints > chartPointBudget) {
    const [oldest, cached] = cache.entries().next().value!;
    cachedPoints -= cached.points;
    cache.delete(oldest);
  }
}
const requests = new Map<string, RequestEntry>();
const queue: (() => void)[] = [];
let running = 0;
function runNext() {
  while (running < 2 && queue.length) {
    running++;
    queue.shift()!();
  }
}

function subscribe(key: string) {
  let entry = requests.get(key);
  if (!entry || entry.controller.signal.aborted) {
    const controller = new AbortController();
    const promise = new Promise<Result>((resolve, reject) => {
      queue.push(() => {
        const {signal} = controller;
        Promise.resolve().then(() => {
          signal.throwIfAborted();
          return fetch(`/capital-lab/scenarios?${key}`, {signal});
        }).then(response => {
          if (!response.ok) throw new Error("Escenario no disponible");
          return response.json();
        }).then(result => {
          signal.throwIfAborted();
          remember(key, result);
          resolve(result);
        }).catch(reject).finally(() => {
          running--;
          runNext();
        });
      });
      runNext();
    });
    const created = {promise, controller, subscribers: 0};
    requests.set(key, created);
    const clear = () => { if (requests.get(key) === created) requests.delete(key); };
    promise.then(clear, clear);
    entry = created;
  }
  entry.subscribers++;
  const active = entry;
  return {promise: active.promise, release: () => {
    active.subscribers--;
    queueMicrotask(() => { if (!active.subscribers) active.controller.abort(); });
  }};
}

export function scenarioQuery(search: Search, scenario: Scenario, view: View, compareBy?: "strategy" | "method") {
  return reportQuery({
    ...search, ...scenario, compare_by: compareBy, history_page: undefined, history_size: undefined,
    history_search: undefined, history_status: undefined, history_sort: undefined, history_direction: undefined,
  }, view).toString();
}

export function useScenarios(keys: string[]) {
  const signature = keys.join("\n");
  const [state, setState] = useState<{signature: string; results: Record<string, Result | null>}>({signature: "", results: {}});
  useEffect(() => {
    let current = true;
    const queries = signature ? [...new Set(signature.split("\n"))] : [];
    setState({signature, results: Object.fromEntries(queries.flatMap(key => {
      const result = cache.get(key)?.result;
      return result ? [[key, result]] : [];
    }))});
    const subscriptions = queries.map(key => {
      const subscription = subscribe(key);
      const update = (result: Result | null) => {
        if (current) setState(previous => ({
          signature, results: {...previous.results, [key]: result ?? previous.results[key] ?? null},
        }));
      };
      subscription.promise.then(update, () => update(null));
      return subscription;
    });
    return () => {
      current = false;
      subscriptions.forEach(({release}) => release());
    };
  }, [signature]);
  return state.signature === signature ? state.results : {};
}
