"""Structured security-event logging (#340).

One record per security-relevant account event on the
``signseen.security`` logger: a stable event name, the account id
where an account is known, and the resolved client address where
the request is available. Records never carry passwords, tokens,
codes, or raw API keys, and account ids are preferred over email
addresses, so the log is safe to ship to an aggregator and alert
on (credential guessing, lockouts, credential minting).
"""

import logging

from .client_ip import client_ip

log = logging.getLogger("signseen.security")


def log_security_event(event, account_id=None, request=None, **fields):
    """Emit one structured security record. Extra keyword fields
    ride on the record for structured handlers and in the message
    as key=value pairs for plain-text handlers. Callers pass ids
    and names only - never a secret value."""
    ip = client_ip(request) if request is not None else ""
    extra = {
        "event": event,
        "account_id": str(account_id) if account_id else "",
        "client_ip": ip,
    }
    extra.update(fields)
    details = " ".join(
        f"{key}={value}" for key, value in fields.items()
    )
    log.info(
        "security_event event=%s account_id=%s ip=%s %s",
        event,
        extra["account_id"] or "-",
        ip or "-",
        details,
        extra=extra,
    )
