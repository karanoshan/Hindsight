"""Minimal JSON-over-HTTP helper (stdlib only) shared by remote providers."""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from hindsight.providers.base import ProviderError


def http_json(method: str, url: str, payload: dict | None = None, headers: dict | None = None,
              timeout: float = 60) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise ProviderError(f"HTTP {e.code} from {url}: {body}") from None
    except urllib.error.URLError as e:
        raise ProviderError(f"cannot reach {url} ({e.reason})") from None
    except (TimeoutError, OSError) as e:
        raise ProviderError(f"cannot reach {url} ({e})") from None
    except json.JSONDecodeError:
        raise ProviderError(f"non-JSON response from {url}") from None


def http_lines(url: str, payload: dict, headers: dict | None = None, timeout: float = 300):
    """POST JSON and yield the response body line by line (for streamed answers: SSE or NDJSON)."""
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    yield line
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise ProviderError(f"HTTP {e.code} from {url}: {body}") from None
    except urllib.error.URLError as e:
        raise ProviderError(f"cannot reach {url} ({e.reason})") from None
    except (TimeoutError, OSError) as e:
        raise ProviderError(f"connection to {url} failed ({e})") from None
