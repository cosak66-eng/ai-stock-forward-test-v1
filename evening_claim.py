"""Review-only; never dispatches a workflow on import.

Use a shared PostgreSQL primary with a precreated table, INSERT only
(no UPDATE/DELETE/TRUNCATE, or expiry). Bind connection factory to a
trusted service; repository/workflow/day, clock, budget and KRX sessions
must come from the service, never from a dispatch caller. SQLite is
only a same-host test double. All senders AND collectors must participate.
"""
import datetime as dt
from contextlib import closing

DDL = """CREATE TABLE evening_claim (
    repo TEXT NOT NULL, workflow TEXT NOT NULL, trade_day TEXT NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('send','collect')),
    owner TEXT NOT NULL, observed TEXT NOT NULL,
    PRIMARY KEY(repo,workflow,trade_day,phase))"""
KST = dt.timezone(dt.timedelta(hours=9))


def execute_once(connect, *, repo, workflow, day, phase, owner, sessions,
                 clock, budget_seconds, action, test_sqlite=False):
    """Return False when blocked. Losing a response/commit NEVER releases a key.

    budget_seconds = upper bound to completion (startup + work + safety).
    action must enforce its own deadline through all source requests.
    """
    if phase not in ('send', 'collect') or not all(
            isinstance(x, str) and x.strip() == x and x for x in (repo, workflow, owner)):
        raise ValueError('Invalid identity')
    if type(day) is not dt.date or day.weekday() >= 5 or day not in sessions:
        return False
    if type(budget_seconds) is not int or not 0 < budget_seconds < 3600:
        return False
    deadline = dt.datetime.combine(day, dt.time(22), KST)

    def within(now):
        if now.utcoffset() is None:
            raise ValueError('Timezone missing')
        return deadline - dt.timedelta(hours=1) <= now < deadline - dt.timedelta(seconds=budget_seconds)

    now = clock()
    if not within(now):
        return False
    markers = ','.join(['?' if test_sqlite else '%s'] * 6)
    with closing(connect()) as db:
        with closing(db.cursor()) as cursor:
            cursor.execute('INSERT INTO evening_claim (repo,workflow,trade_day,phase,owner,observed) '
                           f'VALUES ({markers}) ON CONFLICT DO NOTHING',
                           (repo, workflow, day.isoformat(), phase, owner, now.isoformat()))
            won = cursor.rowcount == 1
        db.commit()
    if not won or not within(clock()):
        return False
    action(deadline)
    return True
