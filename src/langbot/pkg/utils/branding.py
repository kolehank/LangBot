"""White-label brand identity for this deployment.

The deployment is rebranded to DSimbot. Hosted LangBot services (Space login,
marketplace, the hosted models gateway, release feeds, telemetry and external
update sources) are closed through the shipped configuration defaults in
``templates/config.yaml`` (empty ``space.*`` URLs, ``enable_marketplace: false``,
``disable_telemetry: true``, ``disable_release_check: true``,
``disable_models_service: true``) plus the matching UI/desktop removals. Keep
the client code in place so a future deployment can point the same entry points
at its own services.
"""

from __future__ import annotations

# Display name used in UI strings, CLI banners, MCP server metadata and notices.
BRAND_NAME = 'DSimbot'
