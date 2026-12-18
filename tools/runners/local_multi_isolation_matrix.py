"""Read-only isolation matrix for a local multi-Workspace instance.

Usage:
    LANGBOT_TOKEN=... uv run python -m tools.runners.local_multi_isolation_matrix \
        --base-url http://127.0.0.1:5300 \
        --source-workspace <uuid-a> --target-workspace <uuid-b>

It discovers resources in one Workspace and requests the same resource with the
other Workspace header; any 2xx response is reported as a failure. It never
creates, updates or deletes resources.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any


def _get(base: str, path: str, token: str, workspace: str, timeout: float = 15.0) -> tuple[int, Any]:
    request = urllib.request.Request(
        base.rstrip("/") + path,
        headers={
            "Authorization": f"Bearer {token}",
            "X-Workspace-Id": workspace,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {"raw": body}
        return exc.code, parsed


def _ids(payload: Any, collection: str, key: str = "uuid") -> list[str]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, dict):
        return []
    items = data.get(collection)
    if not isinstance(items, list):
        return []
    return [str(item[key]) for item in items if isinstance(item, dict) and item.get(key)]


def _plugins(payload: Any) -> list[str]:
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    items = data.get("plugins") if isinstance(data, dict) else None
    result = []
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            author = item.get("plugin_author") or item.get("author")
            name = item.get("plugin_name") or item.get("name")
            if author and name:
                result.append(f"{author}/{name}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.environ.get("LANGBOT_BASE_URL", "http://127.0.0.1:5300"))
    parser.add_argument("--source-workspace", required=True)
    parser.add_argument("--target-workspace", required=True)
    parser.add_argument("--image-key", default="")
    args = parser.parse_args()
    token = os.environ.get("LANGBOT_TOKEN", "")
    if not token:
        print("LANGBOT_TOKEN is required", file=sys.stderr)
        return 2

    base = args.base_url
    source = args.source_workspace
    target = args.target_workspace

    endpoints = {
        "bot": ("/api/v1/platform/bots", "bots"),
        "pipeline": ("/api/v1/pipelines", "pipelines"),
        "provider": ("/api/v1/provider/providers", "providers"),
    }
    source_resources: dict[str, list[str]] = {}
    target_resources: dict[str, list[str]] = {}
    for kind, (path, collection) in endpoints.items():
        _, payload = _get(base, path, token, source)
        source_resources[kind] = _ids(payload, collection)
        _, payload = _get(base, path, token, target)
        target_resources[kind] = _ids(payload, collection)

    failures: list[str] = []
    checks = 0

    def check(kind: str, resource_id: str, owner: list[str], other: str, detail_path: str) -> None:
        nonlocal checks
        checks += 1
        status, payload = _get(base, detail_path.format(resource_id), token, other)
        if 200 <= status < 300:
            code = payload.get("code") if isinstance(payload, dict) else None
            if code in (0, "0"):
                failures.append(f"{kind} {resource_id} from {owner} is readable via workspace {other}")
            else:
                failures.append(f"{kind} {resource_id} returned HTTP {status} with code={code!r}")

    detail_paths = {
        "bot": "/api/v1/platform/bots/{}",
        "pipeline": "/api/v1/pipelines/{}",
        "provider": "/api/v1/provider/providers/{}",
    }
    for kind, ids in source_resources.items():
        for resource_id in ids:
            check(kind, resource_id, ["source"], target, detail_paths[kind])
    for kind, ids in target_resources.items():
        for resource_id in ids:
            check(kind, resource_id, ["target"], source, detail_paths[kind])

    _, src_plugins = _get(base, "/api/v1/plugins", token, source)
    _, dst_plugins = _get(base, "/api/v1/plugins", token, target)

    image_check = None
    if args.image_key:
        checks += 1
        status, _ = _get(base, f"/api/v1/files/image/{args.image_key}", token, target)
        image_check = status
        if 200 <= status < 300:
            failures.append("image key from source Workspace is readable via target Workspace")

    result = {
        "base_url": base,
        "source_workspace": source,
        "target_workspace": target,
        "source_resources": source_resources,
        "target_resources": target_resources,
        "source_plugins": _plugins(src_plugins),
        "target_plugins": _plugins(dst_plugins),
        "cross_checks": checks,
        "image_key_cross_status": image_check,
        "failures": failures,
        "status": "pass" if not failures else "fail",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
