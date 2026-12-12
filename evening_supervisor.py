"""Offline prototype for trusted, single-process workers, no workflow wiring.

Run execute_once(..., action=lambda deadline: supervise(deadline, worker, ...)).
The sender/collector must pass the scheduled day independently of runner day.
Worker may use threads, not subprocesses. It writes only to disposable staging;
a successful return is NOT a gate pass or permission to publish. Use external
job containment for supervisor/host loss. Never expire/release a claim on error.
"""
import datetime as dt
from multiprocessing import get_context
from time import monotonic
from evening_claim import KST


def _now():
    return dt.datetime.now(KST)


def _remaining(deadline, clock):
    now = clock()
    if now.utcoffset() is None:
        raise ValueError("missing clock timezone")
    remaining = (deadline - now).total_seconds()
    if not 0 < remaining <= 3600:
        raise TimeoutError("outside same-day window")
    return remaining


def _run(worker, args, deadline, clock, stop, reserve, tx):
    if monotonic() >= stop or _remaining(deadline, clock) <= reserve:
        return
    worker(deadline, *args)
    # os._exit(0) or losing the worker before acknowledgement is ambiguous.
    if monotonic() < stop and _remaining(deadline, clock) > reserve:
        tx.send_bytes(b"done")
    tx.close()


def supervise(deadline, worker, args=(), *, reserve, clock=_now):
    """Fail closed on timeout, lost acknowledgement or worker failure.

    reserve is the validated shutdown margin in seconds, NOT dispatch budget.
    A monotonic ceiling prevents a backward wall-clock jump buying more time.
    """
    if (deadline.utcoffset() is None or deadline.astimezone(KST).time() != dt.time(22)
            or type(reserve) is not int or not 0 < reserve < 3600):
        raise ValueError("invalid KST deadline or margin")
    stop = monotonic() + _remaining(deadline, clock) - reserve
    if monotonic() >= stop:
        raise TimeoutError("insufficient shutdown margin")
    ctx = get_context("spawn")
    rx, tx = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_run, args=(worker, args, deadline, clock, stop, reserve, tx))
    try:
        child.start()
        tx.close()
        while True:
            left = min(stop - monotonic(), _remaining(deadline, clock) - reserve)
            if left <= 0:
                raise TimeoutError("worker deadline; quarantine staging")
            if child.exitcode is not None:
                break
            child.join(min(left, 0.1))
        if child.exitcode != 0 or not rx.poll():
            raise RuntimeError("worker failure; result unknown")
        try:
            ack = rx.recv_bytes(4)
        except (EOFError, OSError) as error:
            raise RuntimeError("lost acknowledgement") from error
        if ack != b"done" or monotonic() >= stop or _remaining(deadline, clock) <= reserve:
            raise RuntimeError("unconfirmed or late result")
    finally:
        tx.close()
        rx.close()
        if child.pid is not None:
            if child.is_alive():
                child.kill()
            child.join()
            child.close()
