"""HTTP helpers: shared argparse flags, httpx client factory, retry."""

from __future__ import annotations

import argparse
import asyncio
import base64
import functools
from typing import Awaitable, Callable, TypeVar

import httpx


def add_auth_args(parser: argparse.ArgumentParser) -> None:
    """Register the standard auth/transport flags on a parser."""
    group = parser.add_argument_group("HTTP / auth")
    group.add_argument(
        "--auth-bearer",
        metavar="TOKEN",
        help="Send Authorization: Bearer <TOKEN>",
    )
    group.add_argument(
        "--auth-basic",
        metavar="USER:PASS",
        help="Send Authorization: Basic <base64(USER:PASS)>",
    )
    group.add_argument(
        "--header", "-H",
        action="append",
        default=[],
        metavar="K:V",
        help="Extra header. Repeatable.",
    )
    group.add_argument(
        "--insecure", "-k",
        action="store_true",
        help="Skip TLS verification.",
    )
    group.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Per-request timeout in seconds (default: 15).",
    )


def headers_from_args(args: argparse.Namespace) -> dict[str, str]:
    """Build the headers dict implied by the parsed auth flags."""
    headers: dict[str, str] = {}
    if getattr(args, "auth_bearer", None):
        headers["Authorization"] = f"Bearer {args.auth_bearer}"
    if getattr(args, "auth_basic", None):
        if ":" not in args.auth_basic:
            raise ValueError("--auth-basic must be USER:PASS")
        encoded = base64.b64encode(args.auth_basic.encode()).decode()
        headers["Authorization"] = f"Basic {encoded}"
    for h in getattr(args, "header", []) or []:
        if ":" not in h:
            raise ValueError(f"--header must be K:V, got {h!r}")
        k, _, v = h.partition(":")
        headers[k.strip()] = v.strip()
    return headers


def client_from_args(
    args: argparse.Namespace,
    *,
    async_client: bool = False,
) -> httpx.Client | httpx.AsyncClient:
    """Build a configured httpx client from parsed flags."""
    kw: dict = {
        "headers": headers_from_args(args),
        "verify": not getattr(args, "insecure", False),
        "timeout": getattr(args, "timeout", 15.0),
        "follow_redirects": True,
    }
    return httpx.AsyncClient(**kw) if async_client else httpx.Client(**kw)


T = TypeVar("T")


def retry(
    attempts: int = 3,
    base_delay: float = 0.5,
) -> Callable[[Callable[..., Awaitable[T]]], Callable[..., Awaitable[T]]]:
    """Exponential-backoff retry for async callables.

    Retries on httpx.TransportError and 5xx responses (when the callable
    returns an httpx.Response).
    """
    def decorator(fn: Callable[..., Awaitable[T]]) -> Callable[..., Awaitable[T]]:
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs) -> T:
            last_exc: Exception | None = None
            for i in range(attempts):
                try:
                    result = await fn(*args, **kwargs)
                    if isinstance(result, httpx.Response) and result.status_code >= 500:
                        if i < attempts - 1:
                            await asyncio.sleep(base_delay * (2**i))
                            continue
                    return result
                except httpx.TransportError as e:
                    last_exc = e
                    if i < attempts - 1:
                        await asyncio.sleep(base_delay * (2**i))
                        continue
                    raise
            if last_exc:
                raise last_exc
            raise RuntimeError("unreachable")  # pragma: no cover
        return wrapper
    return decorator
