"""F.0 candidate logical-cost ledger. No wall-clock signal enters selection.

Counters are logical events, not Python instruction counts. A scope shares one
parent across all nested VM instances, searches and bank evaluations. Budget
exhaustion raises before charging an unaffordable event; callers must discard
any unfinished transaction. Local VM fuel remains an independent safety limit.
"""
from contextvars import ContextVar
from contextlib import contextmanager
from dataclasses import dataclass, field
import time
import resource

VERSION = 'F0-events-v3'
KINDS = ('vm_steps', 'obs_ops', 'qf_lia_ops', 'obj_exp', 'meta_exp')
WEIGHT_KINDS = KINDS[:3]
_ACTIVE = ContextVar('rsi_logical_meter', default=None)

class BudgetExhausted(RuntimeError):
    pass

@dataclass
class Ledger:
    weights: object = None
    limit: object = None
    counts: dict = field(default_factory=lambda: dict.fromkeys(KINDS, 0))
    spent: int = 0
    denied: object = None
    work_limit: object = None
    def __post_init__(self):
        if self.weights is not None:
            if len(self.weights) != 3 or any(type(w) is not int or w <= 0 for w in self.weights):
                raise ValueError('three strictly positive integer weights required')
            self.weights = dict(zip(WEIGHT_KINDS, self.weights))
        if self.limit is not None and (self.weights is None or type(self.limit) is not int or self.limit < 0):
            raise ValueError('nonnegative integer limit requires calibrated weights')
    def charge(self, kind, n=1):
        if kind not in self.counts or type(n) is not int or n < 0:
            raise ValueError('invalid logical event')
        increment = 0 if self.weights is None else self.weights.get(kind, 0) * n
        ceiling = self.limit if self.work_limit is None else self.work_limit
        if ceiling is not None and self.spent + increment > ceiling:
            self.denied = dict(kind=kind, count=n, cost=increment)
            if self.work_limit is not None:
                self.denied.update(ceiling=ceiling, phase='reserved_work')
            raise BudgetExhausted(f'parent U exhausted: {self.spent}+{increment}>{ceiling}')
        self.counts[kind] += n
        self.spent += increment
    def reserve_commit(self, reserve):
        """Reserve capacity, never spend it twice or relax the hard limit."""
        if self.limit is None:
            return
        if type(reserve) is not int or reserve < 0:
            raise ValueError('invalid commit reserve')
        self.work_limit = max(self.spent, self.limit - reserve)
        if self.work_limit > self.limit:
            raise AssertionError('spent beyond hard cap')
    def release_commit(self):
        self.work_limit = None
    def snapshot(self):
        return dict(self.counts, U=None if self.weights is None else self.spent)
    def record(self):
        return dict(version=VERSION, **self.snapshot(), limit=self.limit, denied=self.denied)

@contextmanager
def scope(ledger):
    token = _ACTIVE.set(ledger)
    try:
        yield ledger
    finally:
        _ACTIVE.reset(token)

def current():
    return _ACTIVE.get()

def charge(kind, n=1):
    led = _ACTIVE.get()
    if led is not None:
        led.charge(kind, n)

def mark():
    led = _ACTIVE.get()
    return None if led is None else led.snapshot()

def difference(before):
    if before is None:
        return None
    now = _ACTIVE.get().snapshot()
    return dict(version=VERSION, **{k: now[k]-before[k] if now[k] is not None else None for k in now})

def rss_mb():
    # Linux ru_maxrss: KiB; peak for process, not per generation.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
