"use client";

import {useEffect, useState} from "react";
import {reportQuery, type CapitalReport, type ComparisonRow, type Search, type View} from "./dashboard";

export type Scenario = {strategy: string; method: string; band: string};
type Result = Pick<CapitalReport, "summary" | "chart_curve" | "chart_clock" | "needs_freeze"> & {
  comparison?: {rows: ComparisonRow[]}; probability_of_loss?: number;
};

const cache = new Map<string, {promise: Promise<Result>; time: number}>();
const queue: (() => void)[] = [];
let running = 0;
function runNext() {
  while (running < 2 && queue.length) {
    running++;
    queue.shift()!();
  }
}

function load(key: string) {
  const cached = cache.get(key);
  if (cached && Date.now() - cached.time < 120_000) return cached.promise;
  const promise = new Promise<Result>((resolve, reject) => {
    queue.push(() => {
      fetch(`/capital-lab/scenarios?${key}`).then(response => {
        if (!response.ok) throw new Error("Escenario no disponible");
        return response.json();
      }).then(resolve, reject).finally(() => {
        running--;
        runNext();
      });
    });
    runNext();
  });
  if (cache.size >= 160) cache.delete(cache.keys().next().value!);
  const entry = {promise, time: Infinity};
  cache.set(key, entry);
  promise.then(() => { entry.time = Date.now(); },
    () => { if (cache.get(key)?.promise === promise) cache.delete(key); });
  return promise;
}

export function scenarioQuery(search: Search, scenario: Scenario, view: View, compareBy?: "strategy" | "method") {
  return reportQuery({
    ...search, ...scenario, compare_by: compareBy, history_page: undefined, history_size: undefined,
    history_search: undefined, history_status: undefined, history_sort: undefined, history_direction: undefined,
  }, view).toString();
}

export function useScenarios(keys: string[]) {
  const signature = keys.join("\n");
  const [results, setResults] = useState<Record<string, Result | null>>({});
  useEffect(() => {
    let current = true;
    const queries = signature ? [...new Set(signature.split("\n"))] : [];
    setResults(previous => Object.fromEntries(queries.filter(key => key in previous).map(key => [key, previous[key]])));
    queries.forEach(key => load(key).then(
      result => { if (current) setResults(previous => ({...previous, [key]: result})); },
      () => { if (current) setResults(previous => ({...previous, [key]: null})); },
    ));
    return () => { current = false; };
  }, [signature]);
  return results;
}
