import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('social_preview', ROOT / 'src/langbot/pkg/api/http/controller/social_preview.py')
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SocialPreviewTest(unittest.TestCase):
    def test_cloud_preview_injection_is_disabled(self):
        html = (ROOT / 'web/index.html').read_text()
        self.assertEqual(module.CLOUD_IMAGE, '')
        for host in ['cloud.langbot.app', 'localhost:5300', 'example.com']:
            self.assertEqual(module.cloud_preview_html(html, host), html)

    def test_self_hosted_is_unchanged(self):
        html = '<head><title>DSimbot</title></head>'
        for host in ['localhost:5300', 'example.com', 'cloud.langbot.app.evil.com']:
            self.assertEqual(module.cloud_preview_html(html, host), html)


if __name__ == '__main__':
    unittest.main()
