"""Operational policies. Generated and verified by ATHENA-ENGINEERING."""
DESIGN = ["original", 0, "original", "original"]
import errno


def delays(busy_ms):
    """Backoff in milliseconds only after a complete transaction rolls back."""
    return (50, 100, 200, 400, 800)


def disconnected(error):
    if isinstance(error, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
        return True
    return False


def reserve(demand, cap, slots):
    """First attempts in a workload with recent repeated overlapping timeouts."""
    return demand
