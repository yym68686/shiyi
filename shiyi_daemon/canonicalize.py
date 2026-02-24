from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


@dataclass(frozen=True)
class CanonicalizeRules:
    drop_fragment: bool = True
    remove_params: frozenset[str] = frozenset()
    remove_param_prefixes: tuple[str, ...] = ()


DEFAULT_REMOVE_PARAMS = frozenset(
    {
        "gclid",
        "fbclid",
        "igshid",
        "mc_cid",
        "mc_eid",
        "spm",
        "source",
        "from",
        "ref",
        "ref_src",
        "ref_url",
    }
)

DEFAULT_REMOVE_PARAM_PREFIXES = ("utm_",)


def canonicalize_url(url: str, rules: CanonicalizeRules) -> str:
    try:
        parts = urlsplit(url)
    except Exception:
        return url

    scheme = (parts.scheme or "").lower()
    netloc = parts.netloc

    if "@" in netloc:
        # userinfo present; keep as-is (rare in modern browsing)
        hostport = netloc.split("@", 1)[1]
        userinfo = netloc.split("@", 1)[0]
    else:
        hostport = netloc
        userinfo = ""

    host, sep, port = hostport.partition(":")
    host = host.lower()
    if sep and ((scheme == "http" and port == "80") or (scheme == "https" and port == "443")):
        port = ""
        sep = ""

    netloc_norm = f"{host}{sep}{port}"
    if userinfo:
        netloc_norm = f"{userinfo}@{netloc_norm}"

    query_pairs = []
    for k, v in parse_qsl(parts.query, keep_blank_values=True):
        key = (k or "").lower()
        if key in rules.remove_params:
            continue
        if any(key.startswith(prefix) for prefix in rules.remove_param_prefixes):
            continue
        query_pairs.append((k, v))

    query_norm = urlencode(query_pairs, doseq=True)
    fragment = "" if rules.drop_fragment else parts.fragment

    return urlunsplit((scheme, netloc_norm, parts.path, query_norm, fragment))

