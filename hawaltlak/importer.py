"""Reads files and saves them. Every picture gets a result, so none is lost silently."""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable, Iterator

from . import guard
from .pictures import Picture
from .store import Store

_one_at_a_time = threading.Lock()


def _read(pic: Picture):
    if pic.error:
        return pic, None, "too_big" if pic.error == "too big" else "pdf" if ".pdf" in pic.name.lower() else "unreadable"
    p = guard.read(pic.data)  # in a separate process, so one bad picture cannot stop or harm the rest
    if p is None:
        return pic, None, "unreadable"
    if p.amount is None and not p.reference and not p.sender_account:
        return pic, None, "not_payment"
    return pic, p, ""


def add_files(store: Store, files: Iterable[tuple[str, bytes]], workers: int = 0) -> Iterator[dict]:
    """Yields first {"total": n}, then one result per picture, in order."""
    with _one_at_a_time:
        pics = [p for name, data in files for p in guard.open_file(name, data)]
        yield {"total": len(pics)}
        # Pictures that were read before are not read again.
        old = {p.sha: store.known(p.sha) for p in pics if not p.error}
        with ThreadPoolExecutor(workers or min(12, os.cpu_count() or 2)) as pool:
            jobs = [None if old.get(p.sha) else pool.submit(_read, p) for p in pics]
            try:
                for pic, job in zip(pics, jobs):
                    if job is None:
                        o = old[pic.sha]
                        store.repair_picture(pic)
                        yield {"name": pic.name, "result": "deleted" if o["deleted_at"] else "repeated", "payment_id": o["id"]}
                        continue
                    _, p, error = job.result()
                    yield {"name": pic.name, "result": error} if error else {"name": pic.name, **store.add(pic, p)}
            finally:
                pool.shutdown(wait=False, cancel_futures=True)  # stopped in the middle: do not read the rest
        guard.rest()
