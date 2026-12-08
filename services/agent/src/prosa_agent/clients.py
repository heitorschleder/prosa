"""HTTP clients for the services the agent reads from and acts on.

Every failure becomes one of two exceptions: `DownstreamUnavailable` (could not get an answer:
connection refused, timeout, 5xx; worth retrying) or `DownstreamError` (the service answered
with a 4xx problem; retrying the same request will not help).
"""

from __future__ import annotations

from typing import Any

import httpx


class DownstreamUnavailable(Exception):
    def __init__(self, service: str, message: str) -> None:
        super().__init__(f"{service} is unavailable: {message}")
        self.service = service


class DownstreamError(Exception):
    def __init__(self, service: str, status: int, code: str, detail: str) -> None:
        super().__init__(f"{service} answered {status} {code}: {detail}")
        self.service, self.status, self.code, self.detail = service, status, code, detail


class NotFound(DownstreamError):
    pass


class _Http:
    def __init__(
        self,
        service: str,
        base_url: str,
        timeout_s: float,
        transport: httpx.BaseTransport | None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.service = service
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout_s, transport=transport, headers=headers or {}
        )

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._client.request(method, path, **kwargs)
        except httpx.TimeoutException as e:
            raise DownstreamUnavailable(self.service, f"timed out ({e})") from e
        except httpx.HTTPError as e:
            raise DownstreamUnavailable(self.service, f"unreachable ({e})") from e
        if response.status_code >= 500:
            raise DownstreamUnavailable(self.service, _detail(response) or f"HTTP {response.status_code}")
        if response.is_error:
            code, detail = _problem(response)
            # Not a refusal: the request may still succeed (a request with the same idempotency key is
            # still running, or the caller is being throttled). Callers must treat it as no answer yet.
            if response.status_code in (408, 429) or code == "idempotency-in-progress":
                raise DownstreamUnavailable(self.service, f"{code}: {detail}")
            error = NotFound if response.status_code == 404 else DownstreamError
            raise error(self.service, response.status_code, code, detail)
        try:
            return response.json()
        except ValueError as e:
            raise DownstreamUnavailable(self.service, f"answered {response.status_code} without JSON") from e


def _problem(response: httpx.Response) -> tuple[str, str]:
    try:
        body = response.json()
    except ValueError:
        return str(response.status_code), response.text[:200]
    code = str(body.get("type", "")).rstrip("/").rsplit("/", 1)[-1] or str(
        body.get("title", response.status_code)
    )
    return code, str(body.get("detail") or body.get("title") or "")


def _detail(response: httpx.Response) -> str:
    return _problem(response)[1]


class VintemClient:
    """Vintém payments API, as the merchant whose key it holds."""

    def __init__(
        self, base_url: str, api_key: str, timeout_s: float, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._http = _Http("Vintém", base_url, timeout_s, transport, {"Authorization": f"Bearer {api_key}"})

    def get_payment(self, payment_id: str) -> dict[str, Any]:
        result: dict[str, Any] = self._http.request("GET", f"/payments/{payment_id}")
        return result

    def list_payments(self, limit: int = 100, starting_after: str | None = None) -> dict[str, Any]:
        params: dict[str, str | int] = {"limit": limit}
        if starting_after:
            params["startingAfter"] = starting_after
        result: dict[str, Any] = self._http.request("GET", "/payments", params=params)
        return result

    def refund(self, payment_id: str, amount_minor: int, idempotency_key: str) -> dict[str, Any]:
        result: dict[str, Any] = self._http.request(
            "POST",
            f"/payments/{payment_id}/refunds",
            json={"amountMinor": amount_minor},
            headers={"Idempotency-Key": idempotency_key},
        )
        return result


class BalaioClient:
    """Balaio's public order and tracking reads. Order ids and tracking codes are the capability."""

    def __init__(
        self,
        orders_url: str,
        shipping_url: str,
        timeout_s: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._orders = _Http("Balaio orders", orders_url, timeout_s, transport)
        self._shipping = _Http("Balaio shipping", shipping_url, timeout_s, transport)

    def get_order(self, order_id: str) -> dict[str, Any]:
        result: dict[str, Any] = self._orders.request("GET", f"/orders/{order_id}")
        return result

    def support_orders(self, support_pass: str) -> dict[str, Any] | None:
        """The signed-in buyer's name and newest orders, or None when Balaio no longer accepts the pass."""
        try:
            result: dict[str, Any] = self._orders.request(
                "GET", "/support/orders", headers={"Authorization": f"Bearer {support_pass}"}
            )
        except DownstreamError as e:
            if e.status == 401:
                return None
            raise
        return result

    def order_shipments(self, order_id: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = self._shipping.request("GET", f"/orders/{order_id}/shipments")
        return result

    def tracking(self, code: str) -> dict[str, Any]:
        result: dict[str, Any] = self._shipping.request("GET", f"/tracking/{code}")
        return result


class KnowledgeClient:
    def __init__(self, base_url: str, timeout_s: float, transport: httpx.BaseTransport | None = None) -> None:
        self._http = _Http("The knowledge service", base_url, timeout_s, transport)

    def search(self, query: str, k: int, source: str | None = None) -> list[dict[str, Any]]:
        params: dict[str, str | int] = {"q": query, "k": k}
        if source:
            params["source"] = source
        hits: list[dict[str, Any]] = self._http.request("GET", "/search", params=params)["hits"]
        return hits
