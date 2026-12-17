"""Instance-level ``/llms.txt`` for agents that reach a running DSimbot.

The file is a thin, generated index. Facts that change with the code (version,
deployment mode, agent-facing endpoints) are rendered from the running process,
and everything procedural links to the online documentation, which is
published from ``docs/`` on every merge. Keep it that way: do not copy guide
text in here, link to it.

When an agent-facing entry point changes (a path in ``AGENT_ENDPOINTS``, the
API-key headers, the MCP mount, how API keys are obtained), update this module
in the same PR. ``tests/unit_tests/api/http/test_llms_txt.py`` fails when a
listed endpoint is no longer registered.
"""

from __future__ import annotations

import typing
from urllib.parse import urlsplit

DOCS_BASE = ''
PRODUCT_LLMS_TXT = ''
CLI_REPO = ''
DOC_LANGUAGES = ('en', 'zh', 'ja')

_LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '0.0.0.0', '::1'}


class AgentEndpoint(typing.NamedTuple):
    method: str
    path: str
    auth: str
    summary: str


# Every path here must be a registered Core route (enforced by tests).
AGENT_ENDPOINTS: tuple[AgentEndpoint, ...] = (
    AgentEndpoint('GET', '/api/v1/system/info', 'none', 'Version, deployment mode and feature flags of this instance.'),
    AgentEndpoint(
        'GET',
        '/api/v1/system/context',
        'API key',
        'The Workspace the key is bound to and the permissions it grants.',
    ),
    AgentEndpoint(
        'GET',
        '/api/v1/operations',
        'API key',
        'Live catalog of Workspace operations with input and output schemas (filter with `?q=` or `?domain=`).',
    ),
    AgentEndpoint(
        'POST',
        '/api/v1/operations/{operation_id}',
        'API key',
        'Run one operation with a JSON body matching its input schema.',
    ),
)

MCP_PATH = '/mcp'


def configured_origin(instance_config: typing.Any) -> str:
    """Return the server-configured public origin, or '' when only a loopback default is set.

    Request headers are never consulted, matching the OAuth/WebAuthn origin rule:
    a forged Host header must not change the URLs agents are told to use.
    """
    data = getattr(instance_config, 'data', None) or {}
    api = data.get('api', {}) if isinstance(data, dict) else {}
    if not isinstance(api, dict):
        return ''
    for key in ('webui_url', 'webhook_prefix'):
        candidate = str(api.get(key, '') or '').strip()
        if not candidate:
            continue
        parsed = urlsplit(candidate)
        if parsed.scheme in ('http', 'https') and parsed.netloc and parsed.hostname:
            if parsed.hostname.lower() in _LOOPBACK_HOSTS:
                continue
            return f'{parsed.scheme}://{parsed.netloc}'
    return ''


def render(*, version: str, edition: str, cloud: bool, origin: str) -> str:
    from ....utils import branding

    brand = branding.BRAND_NAME
    base = origin.rstrip('/')
    if base:
        base_line = f'Base URL: {base}'
    else:
        base_line = (
            'Base URL: the origin you fetched this file from (for example `http://<host>:5300`). '
            'The paths below are relative to it.'
        )

    if cloud:
        kind = f'{brand} Cloud, the managed multi-tenant service'
        key_step = (
            'Ask the user to sign in at the base URL, open the target Workspace and create an API key under '
            '**API Integration** with only the scopes the task needs. Keys are bound to one Workspace.'
        )
    else:
        kind = f'a self-hosted {brand} ({edition} edition)'
        key_step = (
            'Ask the user to create an API key in the WebUI (**API Integration** in the sidebar) with only the scopes '
            'the task needs. For automated setups the instance owner may instead set `api.global_api_key` in '
            '`data/config.yaml`.'
        )

    lines = [
        f'# {brand} instance',
        '',
        f'> This is {kind}, running {brand} {version}. {brand} is the platform for AI agents that '
        'work in your chats. This file says how an agent reaches and operates this instance.',
        '',
        base_line,
        '',
        '## Operate this instance',
        '',
        f'1. Get an API key. {key_step} Pass it through an environment variable or secure input; never print it '
        'or paste it into chat.',
        '2. Prefer the CLI (`lbctl`) bound to the base URL, then run `lbctl whoami` to confirm the '
        'Workspace and `lbctl capabilities` before changing anything.',
        '3. Call the Service API directly when the CLI does not cover a task. Send the key as `X-API-Key: <key>` '
        'or `Authorization: Bearer <key>`.',
        '4. Or connect over MCP (streamable HTTP) with the same API key.',
        '5. Confirm before deleting data, overwriting configuration or incurring charges. Verify changes by '
        'reading them back and with a real test message and reply on the target platform.',
        '',
        '## Endpoints on this instance',
        '',
    ]
    for endpoint in AGENT_ENDPOINTS:
        lines.append(f'- `{endpoint.method} {base}{endpoint.path}` ({endpoint.auth}): {endpoint.summary}')
    lines.append(f'- `{base}{MCP_PATH}` (API key): {brand} MCP server for bots, processors, workflows and monitoring.')
    lines += [
        '',
        'Operation names, fields and permissions come from the live catalog above, so they always match this '
        f'version. The documented Service API reference may be newer than {version}.',
        '',
    ]
    return '\n'.join(lines)


def render_for_app(ap: typing.Any) -> str:
    from ....utils import constants

    cloud = getattr(getattr(ap, 'deployment', None), 'mode', 'oss') == 'cloud'
    return render(
        version=constants.semantic_version,
        edition=str(constants.edition),
        cloud=cloud,
        origin=configured_origin(getattr(ap, 'instance_config', None)),
    )
