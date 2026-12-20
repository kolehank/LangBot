#!/usr/bin/env python3
"""DSimbot white-label residual check.

Run after every upstream sync and before pushing a release. Exit 0 means the
brand seams, closed hosted-service defaults and desktop update blocks are still
in place. Deep-water LangBot contracts (package names, env vars, data dirs,
headers, plugin ids) are intentionally not checked here.
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
FAILS: list[str] = []
WARNS: list[str] = []


def read(rel: str) -> str:
    path = ROOT / rel
    if not path.exists():
        FAILS.append(f'{rel}: missing file')
        return ''
    return path.read_text(encoding='utf-8', errors='replace')


def expect(cond: bool, msg: str) -> None:
    if not cond:
        FAILS.append(msg)


def require_token(rel: str, token: str) -> None:
    text = read(rel)
    if text and token not in text:
        FAILS.append(f'{rel}: missing expected token {token!r}')


def forbid_token(rel: str, token: str) -> None:
    text = read(rel)
    if text and token in text:
        FAILS.append(f'{rel}: contains forbidden token {token!r}')


def forbid_regex(rel: str, pattern: str, allow: tuple[str, ...] = ()) -> None:
    text = read(rel)
    for i, line in enumerate(text.splitlines(), 1):
        if re.search(pattern, line) and not any(a in line for a in allow):
            FAILS.append(f'{rel}:{i}: forbidden /{pattern}/: {line.strip()[:160]}')


# 1. Display layer and brand seams.
require_token('src/langbot/pkg/utils/branding.py', "BRAND_NAME = 'DSimbot'")
require_token('src/langbot/__init__.py', 'DSimbot')
require_token('web/src/app/infra/brand.ts', "BRAND_NAME = 'DSimbot'")
require_token('web/src/app/infra/brand.ts', 'EXTERNAL_SERVICES_ENABLED = false')
for var in (
    'SPACE_WEB_URL',
    'DOCS_BASE_URL',
    'CHANGELOG_FEED_URL',
    'SITE_URL',
    'GITHUB_REPO_URL',
    'DISCORD_URL',
):
    require_token('web/src/app/infra/brand.ts', f"{var} = ''")
require_token('web/index.html', '<title>DSimbot</title>')
require_token('desktop/index.html', '<title>DSimbot Desktop</title>')
require_token('desktop/src-tauri/Cargo.toml', 'description = "DSimbot Desktop"')

for root, pattern in (
    ('web/src/i18n', r'(?<![A-Za-z0-9_])LangBot(?![A-Za-z0-9_])'),
    ('desktop/src/locales', r'(?<![A-Za-z0-9_])LangBot(?![A-Za-z0-9_])'),
):
    base = ROOT / root
    if base.is_dir():
        for path in sorted(base.rglob('*.ts')):
            rel = path.relative_to(ROOT).as_posix()
            for i, line in enumerate(path.read_text(encoding='utf-8', errors='replace').splitlines(), 1):
                if re.search(pattern, line):
                    FAILS.append(f'{rel}:{i}: old brand token in UI copy: {line.strip()[:140]}')

require_token('src/langbot/templates/embed/widget.js', 'Powered by DSimbot')

# Dedicated DSimbot sandbox image (vendored from langbot-app/dockerfiles).
require_token('docker/dsimbot-sandbox/Dockerfile', 'WORKDIR /workspace')
require_token('docker/dsimbot-sandbox/tests/smoke_test.py', 'test_default_matplotlib_renders_chinese')
require_token('docker/dsimbot-sandbox/README.md', 'dsimbot-sandbox:latest')


# 2. Shipped config: marketplace install stays available, hosted services stay closed.
config_text = read('src/langbot/templates/config.yaml')


def config_block(name: str) -> str:
    match = re.search(rf'(?m)^{re.escape(name)}:\n((?:[ \t]+.*(?:\n|$)|\n)*)', config_text)
    return match.group(1) if match else ''


plugin_block = config_block('plugin')
space_block = config_block('space')

expect('enable_marketplace: true' in config_text, 'templates/config.yaml: marketplace read/install must stay enabled')
upgrade = re.search(r'(?ms)^    marketplace_upgrade:\n(.*?)(?=^    \S)', config_text)
expect(upgrade is not None and re.search(r'(?m)^        plugins:\s*\[\s*\]\s*$', upgrade.group(1)) is not None,
       'templates/config.yaml: plugin.marketplace_upgrade.plugins must stay [] (no automatic upgrades)')
expect(space_block != '', 'templates/config.yaml: missing space config block')
for token in (
    "url: 'https://space.langbot.app'",
    "models_gateway_api_url: ''",
    "oauth_authorize_url: ''",
    'disable_models_service: true',
    'disable_release_check: true',
    'disable_telemetry: true',
    'execution_trace: off',
):
    expect(token in space_block, f'templates/config.yaml: space.{token} missing')
expect(plugin_block != '', 'templates/config.yaml: missing plugin config block')


# 3. Desktop shell: no upstream updater endpoints or lbctl download fallback.
tauri = ROOT / 'desktop/src-tauri/tauri.conf.json'
if tauri.exists():
    try:
        data = json.loads(tauri.read_text(encoding='utf-8'))
    except ValueError as exc:
        FAILS.append(f'desktop/src-tauri/tauri.conf.json: invalid JSON: {exc}')
        data = {}
    expect(data.get('productName') == 'DSimbot', 'desktop tauri productName is not DSimbot')
    window_title = (((data.get('app') or {}).get('windows') or [{}])[0]).get('title')
    expect(window_title == 'DSimbot Desktop', 'desktop window title is not DSimbot Desktop')
    endpoints = (((data.get('plugins') or {}).get('updater') or {}).get('endpoints')) or []
    expect(endpoints == [], f'desktop updater endpoints must stay empty (got {endpoints!r})')
else:
    FAILS.append('desktop/src-tauri/tauri.conf.json: missing file')

require_token('desktop/src-tauri/src/updates.rs', 'EXTERNAL_UPDATES_ENABLED: bool = false')
require_token('desktop/scripts/fetch-lbctl.mjs', 'LBCTL_DOWNLOAD_BASE')
forbid_token('desktop/scripts/fetch-lbctl.mjs', 'github.com/langbot-app/langbot-cli')


# 4. Built web artifact (when present).
dist_index = ROOT / 'web/dist/index.html'
if dist_index.exists():
    html = dist_index.read_text(encoding='utf-8', errors='replace')
    expect('<title>DSimbot</title>' in html, 'web/dist/index.html title is not DSimbot')
    assets = ROOT / 'web/dist/assets'
    if assets.is_dir():
        bundle = '\n'.join(p.read_text(encoding='utf-8', errors='replace') for p in assets.glob('*.js'))
        for bad in ('https://space.langbot.app', 'https://models.langbot.app', 'https://download.langbot.app', 'github.com/langbot-app'):
            expect(bad not in bundle, f'web/dist JS still contains upstream service URL {bad!r}')
else:
    WARNS.append('web/dist not built; artifact checks skipped')


if FAILS:
    print(f'✗ DSimbot whitelabel check failed ({len(FAILS)} issue(s)):', file=sys.stderr)
    for item in FAILS:
        print(f'  - {item}', file=sys.stderr)
    sys.exit(1)

for item in WARNS:
    print(f'! {item}')
print('✓ DSimbot whitelabel check passed')
