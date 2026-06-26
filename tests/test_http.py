import argparse
import asyncio
import base64

import httpx
import pytest

from scripts.recon.lib import http as lib_http


def _parse(*argv):
    p = argparse.ArgumentParser()
    lib_http.add_auth_args(p)
    return p.parse_args(argv)


def test_bearer_header():
    args = _parse("--auth-bearer", "abc123")
    h = lib_http.headers_from_args(args)
    assert h["Authorization"] == "Bearer abc123"


def test_basic_header():
    args = _parse("--auth-basic", "alice:secret")
    h = lib_http.headers_from_args(args)
    encoded = base64.b64encode(b"alice:secret").decode()
    assert h["Authorization"] == f"Basic {encoded}"


def test_basic_rejects_missing_colon():
    args = _parse("--auth-basic", "alicesecret")
    with pytest.raises(ValueError):
        lib_http.headers_from_args(args)


def test_extra_headers_repeatable():
    args = _parse("-H", "X-Foo: bar", "--header", "X-Baz:qux")
    h = lib_http.headers_from_args(args)
    assert h["X-Foo"] == "bar"
    assert h["X-Baz"] == "qux"


def test_header_rejects_missing_colon():
    args = _parse("-H", "no-colon")
    with pytest.raises(ValueError):
        lib_http.headers_from_args(args)


def test_client_factory_sync_and_async():
    args = _parse("--insecure", "--timeout", "5")
    sync_client = lib_http.client_from_args(args)
    assert isinstance(sync_client, httpx.Client)
    sync_client.close()

    async_client = lib_http.client_from_args(args, async_client=True)
    assert isinstance(async_client, httpx.AsyncClient)
    asyncio.run(async_client.aclose())
