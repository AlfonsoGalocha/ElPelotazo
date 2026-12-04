"""Bounded in-process memoization for deterministic Capital Lab calculations."""

from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock


class CapitalCache:
    def __init__(self, capacity, *, max_weight=None):
        self.capacity = capacity
        self.max_weight = max_weight
        self.weight = 0
        self.entries = OrderedDict()
        self.pending = {}
        self.lock = Lock()

    def get(self, key, calculate, *, weight=1):
        with self.lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                return self.entries[key][0]
            future = self.pending.get(key)
            owner = future is None
            if owner:
                future = self.pending[key] = Future()
        if not owner:
            return future.result()
        try:
            result = calculate()
            with self.lock:
                if self.max_weight is None or weight <= self.max_weight:
                    self.entries[key] = (result, weight)
                    self.weight += weight
                    while len(self.entries) > self.capacity or (
                        self.max_weight is not None and self.weight > self.max_weight
                    ):
                        _, (_, removed) = self.entries.popitem(last=False)
                        self.weight -= removed
            future.set_result(result)
            return result
        except BaseException as exc:
            future.set_exception(exc)
            raise
        finally:
            with self.lock:
                del self.pending[key]
