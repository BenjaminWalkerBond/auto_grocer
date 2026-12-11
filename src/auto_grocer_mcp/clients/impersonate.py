"""httpx-compatible async client backed by curl_cffi browser impersonation.

H-E-B sits behind Imperva/Incapsula, which fingerprints the TLS handshake and
HTTP/2 SETTINGS frame. Plain httpx presents a Python fingerprint while sending
cookies minted by a real Chrome (nodriver) — an easy mismatch to flag.
curl_cffi replays Chrome's network fingerprint instead.

This wrapper exposes just the slice of the httpx.AsyncClient API that
HEBGraphQLClient uses (get/post/request/aclose, response.text/.json()/
.status_code/.headers/.raise_for_status()) and re-raises failures as httpx
exceptions, so the client's existing ``except httpx.HTTPError`` handling
keeps working unchanged.

Set HEB_HTTP_IMPERSONATE=off to fall back to plain httpx, or to another
curl_cffi target (e.g. chrome131) to pin a specific Chrome version.
"""
from __future__ import annotations

import os
from typing import Any

import httpx

# Headers curl_cffi derives from the impersonation target. Overriding them
# with a hand-written value (e.g. a stale Chrome/120 UA) would contradict the
# TLS fingerprint, which defeats the point.
_TARGET_OWNED_HEADERS = {
    "user-agent",
    "sec-ch-ua",
    "sec-ch-ua-mobile",
    "sec-ch-ua-platform",
    "accept-encoding",
}


def impersonate_target() -> str | None:
    """Return the curl_cffi target to use, or None when impersonation is off."""
    value = os.getenv("HEB_HTTP_IMPERSONATE", "chrome").strip().lower()
    if value in ("", "0", "off", "false", "no", "httpx"):
        return None
    return value


class _Response:
    """Wrap a curl_cffi response so raise_for_status raises httpx errors."""

    def __init__(self, raw: Any, method: str):
        self._raw = raw
        self._method = method
        self.status_code: int = raw.status_code
        self.headers = raw.headers
        self.url = str(raw.url)

    @property
    def text(self) -> str:
        return self._raw.text

    @property
    def content(self) -> bytes:
        return self._raw.content

    def json(self, **kwargs: Any) -> Any:
        return self._raw.json(**kwargs)

    def raise_for_status(self) -> _Response:
        if self.status_code >= 400:
            request = httpx.Request(self._method, self.url)
            response = httpx.Response(
                self.status_code,
                headers=dict(self.headers.items()) if self.headers else None,
                content=self.content,
                request=request,
            )
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code} for {self._method} {self.url}",
                request=request,
                response=response,
            )
        return self


class ImpersonatedAsyncClient:
    """Minimal httpx.AsyncClient stand-in using curl_cffi's AsyncSession."""

    def __init__(
        self,
        *,
        impersonate: str,
        timeout: float = 30.0,
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
        follow_redirects: bool = True,
    ):
        from curl_cffi.requests import AsyncSession

        safe_headers = {
            k: v for k, v in (headers or {}).items() if k.lower() not in _TARGET_OWNED_HEADERS
        }
        self._follow_redirects = follow_redirects
        self._session = AsyncSession(
            impersonate=impersonate,
            timeout=timeout,
            headers=safe_headers,
            cookies=cookies or {},
            allow_redirects=follow_redirects,
        )

    async def request(self, method: str, url: str, **kwargs: Any) -> _Response:
        from curl_cffi.requests.errors import RequestsError

        if "follow_redirects" in kwargs:
            kwargs["allow_redirects"] = kwargs.pop("follow_redirects")
        try:
            raw = await self._session.request(method.upper(), url, **kwargs)
        except RequestsError as e:
            raise httpx.TransportError(f"curl_cffi {method} {url} failed: {e}") from e
        return _Response(raw, method.upper())

    async def get(self, url: str, **kwargs: Any) -> _Response:
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs: Any) -> _Response:
        return await self.request("POST", url, **kwargs)

    async def aclose(self) -> None:
        await self._session.close()


def make_async_client(
    *,
    timeout: float = 30.0,
    headers: dict[str, str] | None = None,
    cookies: dict[str, str] | None = None,
    follow_redirects: bool = True,
) -> Any:
    """Build an impersonating client, or a plain httpx client if disabled."""
    target = impersonate_target()
    if target is None:
        return httpx.AsyncClient(
            timeout=httpx.Timeout(timeout),
            headers=headers,
            cookies=cookies,
            follow_redirects=follow_redirects,
        )
    return ImpersonatedAsyncClient(
        impersonate=target,
        timeout=timeout,
        headers=headers,
        cookies=cookies,
        follow_redirects=follow_redirects,
    )
