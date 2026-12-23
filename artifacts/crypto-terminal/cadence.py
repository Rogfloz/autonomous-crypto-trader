"""Monitoring cadence, not candle or trading-signal cadence."""
TARGET_SECONDS = 15
WATCHLIST_SECONDS = 60
SCAN_SECONDS = 300
SCAN_STALE_SECONDS = 420  # Five-minute schedule plus two-minute completion allowance.

def next_scan_time(now):
    return (int(now)//SCAN_SECONDS+1)*SCAN_SECONDS+5

def next_watchlist_time(started,finished):
    return started+WATCHLIST_SECONDS if finished-started<WATCHLIST_SECONDS else finished+WATCHLIST_SECONDS

def remaining_delay(elapsed):
    # Skip missed ticks entirely; never burst through a catch-up backlog.
    return TARGET_SECONDS - elapsed if elapsed < TARGET_SECONDS else TARGET_SECONDS

def error_backoff(failures):
    return min(300, TARGET_SECONDS * 2 ** min(failures, 5))
