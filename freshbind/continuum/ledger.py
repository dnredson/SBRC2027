"""Persistent, cross-process spending ledger for paid decider APIs (stdlib only: sqlite3).

Why: the per-instance reservation in RemoteBackend forgets everything on restart and is not shared
between processes.  A campaign needs one authoritative account that survives crashes and resumes.

Model
  campaign  name, budget_usd, max_calls, max_calls_per_min, status active|stopped, stop_reason
  entry     one billable request: request_key (unique per campaign, makes resumption idempotent),
            state reserved -> committed | released | unknown, reserved_usd, cost_usd, tokens, pid

Rules (all inside BEGIN IMMEDIATE transactions, so concurrent processes serialise on the database):
  reserve   refuses unless the campaign is active, the request key is not already committed, the
            call count (committed + reserved + unknown) stays below max_calls, the calls started in the
            last 60 s stay below max_calls_per_min (if set) and spent + outstanding + estimate <= budget.
            Hitting the budget or the call cap STOPS the campaign (persistent; only `resume` with a
            higher limit reopens it).
  commit    records the billed cost reported by the provider (usage x prices) and releases the
            reservation.  A cost above the reservation is recorded as is and can stop the campaign.
  release   only when the request certainly was not billed (never sent, or rejected before
            processing, e.g. HTTP 400/401/403/404/413).
  unknown   ambiguous failures (timeouts, 5xx/529, dropped connections): the reservation is KEPT as
            spent (conservative); reconcile later against the Console.
  recover   on start, reservations of processes that no longer exist become `unknown`.
The ledger does not know the workspace spend limit set in the Anthropic Console: that limit is the
outer safety net and must be configured by the researcher.
"""
import json
import os
import sqlite3
import threading
import time

DEFAULT_PATH = os.path.join(os.path.expanduser("~"), ".local", "state", "freshbind", "api_ledger.sqlite3")
NOT_BILLED_HTTP = (400, 401, 403, 404, 413)
EPS_USD = 1e-9      # budget comparisons tolerate float summation error (one nano-dollar, far below billing)


class BudgetStop(RuntimeError):
    """The campaign is stopped (budget, call cap, manual) or the next request does not fit."""


class AlreadyDone(RuntimeError):
    """The request key was already committed (resumption): skip, do not pay twice."""


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


class Ledger(object):
    def __init__(self, path=DEFAULT_PATH, timeout_s=30.0):
        """One SQLite connection per thread (sqlite3 objects are thread-bound); processes and threads
        serialise on the database file through BEGIN IMMEDIATE."""
        self.path, self.timeout = path, timeout_s
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, mode=0o700, exist_ok=True)
        new = not os.path.exists(path)
        self._local, self._conns, self._conns_lock = threading.local(), [], threading.Lock()
        db = self.db
        if new:
            os.chmod(path, 0o600)
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS campaign(
              name TEXT PRIMARY KEY, budget_usd REAL NOT NULL, max_calls INTEGER NOT NULL,
              max_calls_per_min INTEGER, status TEXT NOT NULL, stop_reason TEXT, created REAL, meta TEXT);
            CREATE TABLE IF NOT EXISTS entry(
              id INTEGER PRIMARY KEY AUTOINCREMENT, campaign TEXT NOT NULL, request_key TEXT NOT NULL,
              state TEXT NOT NULL, reserved_usd REAL NOT NULL, cost_usd REAL, tokens_in INTEGER,
              tokens_out INTEGER, pid INTEGER, started REAL, finished REAL, note TEXT,
              UNIQUE(campaign, request_key));
            CREATE TABLE IF NOT EXISTS event(t REAL, campaign TEXT, kind TEXT, detail TEXT);
        """)

    @property
    def db(self):
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=self.timeout, isolation_level=None)
            conn.execute("PRAGMA synchronous=FULL")
            self._local.conn = conn
            with self._conns_lock:
                self._conns.append(conn)
        return conn

    # ------------------------------------------------------------------ helpers
    def _tx(self):
        self.db.execute("BEGIN IMMEDIATE")

    def _log(self, campaign, kind, detail):
        self.db.execute("INSERT INTO event VALUES(?,?,?,?)", (time.time(), campaign, kind, json.dumps(detail)))

    def _campaign(self, name):
        row = self.db.execute("SELECT budget_usd, max_calls, max_calls_per_min, status, stop_reason FROM campaign "
                              "WHERE name=?", (name,)).fetchone()
        if row is None:
            raise BudgetStop("unknown campaign %s" % name)
        return dict(budget=row[0], max_calls=row[1], per_min=row[2], status=row[3], reason=row[4])

    def _totals(self, name):
        spent, = self.db.execute("SELECT COALESCE(SUM(cost_usd),0) FROM entry WHERE campaign=? AND state='committed'",
                                 (name,)).fetchone()
        outstanding, = self.db.execute("SELECT COALESCE(SUM(reserved_usd),0) FROM entry WHERE campaign=? AND "
                                       "state IN ('reserved','unknown')", (name,)).fetchone()
        calls, = self.db.execute("SELECT COUNT(*) FROM entry WHERE campaign=? AND state IN "
                                 "('reserved','committed','unknown')", (name,)).fetchone()
        return spent, outstanding, calls

    def _stop(self, name, reason):
        self.db.execute("UPDATE campaign SET status='stopped', stop_reason=? WHERE name=? AND status='active'",
                        (reason, name))
        self._log(name, "stop", dict(reason=reason))

    # ------------------------------------------------------------------ campaign management
    def open(self, name, budget_usd, max_calls, max_calls_per_min=None, meta=None):
        """Create a campaign, or check that an existing one has the same limits (resumption)."""
        if not (budget_usd > 0 and max_calls > 0):
            raise ValueError("budget and max_calls must be positive")
        self._tx()
        try:
            row = self.db.execute("SELECT budget_usd, max_calls FROM campaign WHERE name=?", (name,)).fetchone()
            if row is None:
                self.db.execute("INSERT INTO campaign VALUES(?,?,?,?, 'active', NULL, ?, ?)",
                                (name, float(budget_usd), int(max_calls), max_calls_per_min, time.time(),
                                 json.dumps(meta or {})))
                self._log(name, "open", dict(budget=budget_usd, max_calls=max_calls))
            elif (row[0], row[1]) != (float(budget_usd), int(max_calls)):
                raise ValueError("campaign %s exists with other limits; use resume() to change them" % name)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return self.recover(name)

    def resume(self, name, budget_usd, max_calls, reason):
        """Explicitly reopen a stopped campaign with new (never lower than spent) limits."""
        self._tx()
        try:
            spent, outstanding, calls = self._totals(name)
            if budget_usd < spent + outstanding - EPS_USD or max_calls < calls:
                raise ValueError("new limits below what is already spent or reserved")
            self.db.execute("UPDATE campaign SET budget_usd=?, max_calls=?, status='active', stop_reason=NULL "
                            "WHERE name=?", (float(budget_usd), int(max_calls), name))
            self._log(name, "resume", dict(budget=budget_usd, max_calls=max_calls, reason=reason))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def stop(self, name, reason="manual"):
        self._tx()
        self._stop(name, reason)
        self.db.execute("COMMIT")

    def recover(self, name):
        """Reservations held by dead processes become `unknown` (still counted as spent)."""
        self._tx()
        n = 0
        for eid, pid in self.db.execute("SELECT id, pid FROM entry WHERE campaign=? AND state='reserved'",
                                        (name,)).fetchall():
            if pid is None or not _alive(pid):
                self.db.execute("UPDATE entry SET state='unknown', note='orphaned reservation', finished=? "
                                "WHERE id=?", (time.time(), eid))
                n += 1
        if n:
            self._log(name, "recover", dict(orphaned=n))
        self.db.execute("COMMIT")
        return n

    # ------------------------------------------------------------------ per request
    def done(self, name, request_key):
        row = self.db.execute("SELECT state FROM entry WHERE campaign=? AND request_key=?",
                              (name, request_key)).fetchone()
        return row is not None and row[0] == "committed"

    def reserve(self, name, request_key, estimate_usd):
        if not (estimate_usd > 0):
            raise ValueError("estimate must be positive")
        self._tx()
        try:
            c = self._campaign(name)
            if c["status"] != "active":
                raise BudgetStop("campaign %s stopped: %s" % (name, c["reason"]))
            row = self.db.execute("SELECT id, state FROM entry WHERE campaign=? AND request_key=?",
                                  (name, request_key)).fetchone()
            if row is not None and row[1] == "committed":
                raise AlreadyDone(request_key)
            if row is not None and row[1] in ("reserved", "unknown"):
                raise BudgetStop("request %s has an open or ambiguous reservation; reconcile first" % request_key)
            spent, outstanding, calls = self._totals(name)
            stop = None
            if calls >= c["max_calls"]:
                stop = ("max_calls", "call cap reached")
            elif spent + outstanding + estimate_usd > c["budget"] + EPS_USD:
                stop = ("budget", "budget: spent %.6f + outstanding %.6f + next %.6f > %.6f" % (
                    spent, outstanding, estimate_usd, c["budget"]))
            if stop:
                self._stop(name, stop[0])
                self.db.execute("COMMIT")          # the stop is persistent even though the request is refused
                raise BudgetStop(stop[1])
            if c["per_min"]:
                recent, = self.db.execute("SELECT COUNT(*) FROM entry WHERE campaign=? AND started>?",
                                          (name, time.time() - 60.0)).fetchone()
                if recent >= c["per_min"]:
                    raise BudgetStop("rate: %d calls in the last minute" % recent)   # transient, not a stop
            if row is not None:     # released earlier (never billed): reuse the key
                self.db.execute("UPDATE entry SET state='reserved', reserved_usd=?, pid=?, started=?, finished=NULL, "
                                "note=NULL WHERE id=?", (estimate_usd, os.getpid(), time.time(), row[0]))
                eid = row[0]
            else:
                cur = self.db.execute("INSERT INTO entry(campaign, request_key, state, reserved_usd, pid, started) "
                                      "VALUES(?,?, 'reserved', ?,?,?)",
                                      (name, request_key, estimate_usd, os.getpid(), time.time()))
                eid = cur.lastrowid
            self.db.execute("COMMIT")
            return eid
        except BudgetStop:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def _finish(self, eid, state, cost=None, tin=None, tout=None, note=None):
        self._tx()
        try:
            row = self.db.execute("SELECT campaign, state FROM entry WHERE id=?", (eid,)).fetchone()
            if row is None or row[1] != "reserved":
                raise ValueError("entry %s is not an open reservation" % eid)
            self.db.execute("UPDATE entry SET state=?, cost_usd=?, tokens_in=?, tokens_out=?, finished=?, note=? "
                            "WHERE id=?", (state, cost, tin, tout, time.time(), note, eid))
            c = self._campaign(row[0])
            spent, outstanding, _ = self._totals(row[0])
            if spent + outstanding >= c["budget"] - EPS_USD:
                self._stop(row[0], "budget")
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def commit(self, eid, cost_usd, tokens_in=None, tokens_out=None):
        self._finish(eid, "committed", cost_usd, tokens_in, tokens_out)

    def release(self, eid, note):
        self._finish(eid, "released", note=note)

    def unknown(self, eid, note):
        self._finish(eid, "unknown", note=note)

    def status(self, name):
        c = self._campaign(name)
        spent, outstanding, calls = self._totals(name)
        states = dict(self.db.execute("SELECT state, COUNT(*) FROM entry WHERE campaign=? GROUP BY state",
                                      (name,)).fetchall())
        c["stop_reason"] = c.pop("reason")
        return dict(c, spent_usd=spent, outstanding_usd=outstanding, calls=calls, states=states,
                    remaining_usd=c["budget"] - spent - outstanding)

    def close(self):
        with self._conns_lock:
            for c in self._conns:
                try:
                    c.close()
                except sqlite3.ProgrammingError:     # created in another, finished thread
                    pass
            self._conns = []
        self._local = threading.local()
