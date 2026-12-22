"""Causal remaining-work estimation for a FIFO worker with `slots` parallel slots.  Python >= 3.6, stdlib only.

The worker knows, at a read instant t, only:
  * the requests WAITING (admitted, not started), in FIFO order, with their class;
  * the requests RUNNING, with class and elapsed time since start (t - start);
  * service times of requests that COMPLETED before t (the model is updated only at completion).
It never sees the service time of a request that has not finished.  Estimates:
  work_naive_ms   sum over waiting of mean_c + sum over running of max(0, mean_c - elapsed)
  work_ms         sum over waiting of mean_c + sum over running of E[S - e | S > e]   (conditional residual,
                  empirical, from past completions of the same class; fallback rules declared in `tail`)
  wait_next_ms    FIFO first-availability for a NEW arrival: slots free at the running residuals, waiting jobs
                  assigned in order to the earliest free slot with their class mean; the new request starts at
                  the earliest slot after that (for slots = 1 this equals work_ms)
Classes with no completed sample use the pooled mean, else the declared prior (prior_ms), else are reported as
`unknown` and contribute 0 (never fabricated silently).
"""
import bisect
import collections
import time


class ServiceModel(object):
    """Per-class bounded window of completed service times (ms).  Only `add` (called at completion) changes it."""

    def __init__(self, window=200, prior_ms=None):
        self.window = window
        self.prior = dict(prior_ms or {})
        self.fifo = collections.defaultdict(collections.deque)   # insertion order, for eviction
        self.sorted = collections.defaultdict(list)              # same values, sorted
        self.sums = collections.defaultdict(float)

    def add(self, klass, ms):
        q, s = self.fifo[klass], self.sorted[klass]
        q.append(ms)
        bisect.insort(s, ms)
        self.sums[klass] += ms
        if len(q) > self.window:
            old = q.popleft()
            del s[bisect.bisect_left(s, old)]
            self.sums[klass] -= old

    def n(self, klass):
        return len(self.fifo.get(klass, ()))

    def mean(self, klass):
        k = len(self.fifo.get(klass, ()))
        if k:
            return self.sums[klass] / k, "class"
        tot = sum(len(v) for v in self.fifo.values())
        if klass in self.prior:
            return float(self.prior[klass]), "prior"
        if tot:
            return sum(self.sums.values()) / tot, "pooled"
        return None, "unknown"

    def residual(self, klass, elapsed_ms):
        """E[S - e | S > e] from the class window; (value, rule)."""
        s = self.sorted.get(klass)
        if s:
            i = bisect.bisect_right(s, elapsed_ms)
            above = len(s) - i
            if above:
                tail_sum = self._suffix_sum(s, i)
                return tail_sum / above - elapsed_ms, "conditional"
            return 0.0, "tail_unseen"            # elapsed beyond every completed sample: no evidence of more work
        m, rule = self.mean(klass)
        if m is None:
            return 0.0, "unknown"
        return max(0.0, m - elapsed_ms), "mean_" + rule

    @staticmethod
    def _suffix_sum(s, i):
        return sum(s[i:])

    def size_bytes(self):
        return sum(16 * len(v) for v in self.fifo.values()) * 2


def estimate(waiting, running, slots, model):
    """waiting: [klass] in FIFO order; running: [(klass, elapsed_ms)]; returns a dict (all ms)."""
    t0 = time.perf_counter()
    rules = collections.Counter()
    naive = cond = 0.0
    free = []
    for klass, e in running:
        m, rule_m = model.mean(klass)
        naive += max(0.0, (m or 0.0) - e)
        r, rule = model.residual(klass, e)
        rules[rule] += 1
        cond += r
        free.append(r)
    free += [0.0] * max(0, slots - len(free))
    free.sort()
    wait_means = []
    for klass in waiting:
        m, rule = model.mean(klass)
        rules["wait_" + rule] += 1
        m = m or 0.0
        wait_means.append(m)
        naive += m
        cond += m
    for m in wait_means:                         # FIFO assignment to the earliest free slot
        f = free.pop(0)
        bisect.insort(free, f + m)
    return dict(work_ms=cond, work_naive_ms=naive, wait_next_ms=free[0] if free else 0.0,
                rules=dict(rules), est_us=(time.perf_counter() - t0) * 1e6)


class QueueDetail(object):
    """Live request table of a worker: admission, start, end of execution, completion (reply).  Thread-safe
    through the caller's lock.  `snapshot(now)` returns only what is known at `now`.  A job is WAITING until its
    start is observed, RUNNING until its end is observed, then ENDED until the reply leaves (finish)."""

    def __init__(self, slots, model=None, clock=None):
        self.slots = slots
        self.model = model or ServiceModel()
        self.clock = clock or time.monotonic
        self.jobs = collections.OrderedDict()     # rid -> [klass, t_adm, t_start or None, ended]
        self.started_total = 0

    def admit(self, rid, klass, now=None):
        self.jobs[rid] = [klass, self.clock() if now is None else now, None, False]

    def start(self, rid, now=None):
        j = self.jobs.get(rid)
        if j is not None and j[2] is None:
            j[2] = self.clock() if now is None else now
            self.started_total += 1

    def end(self, rid):
        j = self.jobs.get(rid)
        if j is not None:
            j[3] = True

    def observe(self, records):
        """records: {rid: (state 'S'|'E', start_or_end_mono, child)} as last written by each pool child.  A child
        record shows the job it is running (S) or has just finished (E); a child's previous job is finished."""
        for rid, (state, t, _child) in records.items():
            j = self.jobs.get(rid)
            if j is None:
                continue
            if j[2] is None:
                self.start(rid, t if state == "S" else None)
            if state == "E":
                j[3] = True

    def finish(self, rid, service_ms, now=None):
        klass = self.jobs.pop(rid)[0]
        if service_ms is not None:
            self.model.add(klass, service_ms)

    def snapshot(self, now=None):
        now = self.clock() if now is None else now
        waiting = [j[0] for j in self.jobs.values() if j[2] is None]
        running = [(j[0], max(0.0, (now - j[2]) * 1000.0)) for j in self.jobs.values()
                   if j[2] is not None and not j[3]]
        est = estimate(waiting, running, self.slots, self.model)
        cls = collections.Counter(j[0] for j in self.jobs.values())
        oldest_wait = max([(now - j[1]) * 1000.0 for j in self.jobs.values() if j[2] is None] or [0.0])
        est.update(n_wait=len(waiting), n_run=len(running), n_end=sum(1 for j in self.jobs.values() if j[3]),
                   classes=dict(cls), oldest_wait_ms=oldest_wait,
                   run_elapsed_ms=[round(e, 1) for _, e in running], model_n={k: self.model.n(k) for k in cls},
                   model_bytes=self.model.size_bytes())
        return est
