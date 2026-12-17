"""Crawler-visible preview for the hosted Cloud frontend only.

The hosted Cloud deployment is not used by this white-label build, so the
injection is disabled and the page is returned unchanged.
"""

CLOUD_IMAGE = ''


def cloud_preview_html(html: str, hostname: str) -> str:
    return html
