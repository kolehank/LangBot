/**
 * White-label brand constants and external-service switches.
 *
 * The deployment is rebranded to DSimbot and every LangBot-hosted service
 * (Space account login, marketplace, the hosted model gateway, changelog /
 * release feeds and external documentation links) is closed. Keep the client
 * code in place so a future deployment can point these entry points at its own
 * services by flipping the flag and filling in the URLs.
 */
export const BRAND_NAME = 'DSimbot';
export const EXTERNAL_SERVICES_ENABLED = false;
export const SPACE_WEB_URL = '';
export const DOCS_BASE_URL = '';
export const CHANGELOG_FEED_URL = '';
export const SITE_URL = '';
export const GITHUB_REPO_URL = '';
export const DISCORD_URL = '';
