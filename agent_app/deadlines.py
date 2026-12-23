from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from typing import TypeVar

T = TypeVar("T")

# Bound the number of in-flight calls, including calls that outlive a timeout.
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="agent-call")


class CallDeadlineExceeded(RuntimeError):
    pass


def within_deadline(operation: Callable[[], T], seconds: float) -> T:
    future = _pool.submit(operation)
    try:
        return future.result(timeout=seconds)
    except TimeoutError:
        if future.done():
            # Distinguish a real operation error from an expired wait.
            return future.result()
        future.cancel()
        raise CallDeadlineExceeded from None
