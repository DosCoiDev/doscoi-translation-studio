"""Run user regexes with an OS process deadline, including catastrophic patterns."""
import multiprocessing
import re


def _search(connection, pattern, text):
    try:
        connection.send((True, bool(re.search(pattern, text))))
    except re.error as exc:
        connection.send((False, str(exc)))
    finally:
        connection.close()


def safe_search(pattern, text, timeout=0.8):
    # Validate syntax in the parent; compilation itself does not backtrack.
    re.compile(pattern)
    context = multiprocessing.get_context("spawn")
    receiving, sending = context.Pipe(duplex=False)
    process = context.Process(target=_search, args=(sending, pattern, text), daemon=True)
    process.start()
    sending.close()
    try:
        if not receiving.poll(timeout):
            raise ValueError("Custom regex exceeded its execution time limit")
        ok, value = receiving.recv()
        if not ok:
            raise ValueError("Invalid custom regex: " + value)
        return value
    finally:
        receiving.close()
        if process.is_alive():
            process.terminate()
        process.join(1)
