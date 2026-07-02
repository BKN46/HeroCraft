from __future__ import annotations

from collections.abc import Mapping
from ipaddress import ip_address, ip_network
from typing import Any

from fastapi import Request

from ..config import settings


def _header_value(headers: Mapping[str, str] | Mapping[str, Any], key: str) -> Any:
    direct = headers.get(key)
    if direct is not None:
        return direct
    lower_key = key.lower()
    for header_key, value in headers.items():
        if header_key.lower() == lower_key:
            return value
    return None


def _normalize_ip(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate or len(candidate) > 64:
        return None
    try:
        return str(ip_address(candidate))
    except ValueError:
        return None


def _trusted_peer(peer_host: str | None, trusted_proxy_cidrs: tuple[str, ...]) -> bool:
    peer_ip = _normalize_ip(peer_host)
    if peer_ip is None:
        return False
    address = ip_address(peer_ip)
    for cidr in trusted_proxy_cidrs:
        try:
            network = ip_network(cidr, strict=False)
        except ValueError:
            continue
        if address.version == network.version and address in network:
            return True
    return False


def _forwarded_for_ip(headers: Mapping[str, str] | Mapping[str, Any]) -> str | None:
    value = _header_value(headers, "x-forwarded-for")
    if not isinstance(value, str):
        return None
    first = value.strip().split(",", 1)[0].strip()
    return _normalize_ip(first)


def client_ip_from_headers_and_peer(
    headers: Mapping[str, str] | Mapping[str, Any],
    peer_host: str | None,
    trusted_proxy_cidrs: tuple[str, ...] | None = None,
) -> str | None:
    proxy_cidrs = settings.trusted_proxy_cidrs if trusted_proxy_cidrs is None else trusted_proxy_cidrs
    peer_ip = _normalize_ip(peer_host)
    if _trusted_peer(peer_host, proxy_cidrs):
        for header_ip in (
            _normalize_ip(_header_value(headers, "eo-ip")),
            _forwarded_for_ip(headers),
            _normalize_ip(_header_value(headers, "x-real-ip")),
        ):
            if header_ip is not None:
                return header_ip
    return peer_ip


def client_ip_from_request(request: Request) -> str | None:
    peer_host = request.client.host if request.client is not None else None
    return client_ip_from_headers_and_peer(request.headers, peer_host)
