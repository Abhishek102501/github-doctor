"""HTML dashboard tests: escaping, URL safety, self-containment, CSP."""

import unittest

from github_doctor.html_report import render_html, safe_url
from tests.helpers import bad_result, minimal_result, sample_result

PAYLOAD = "<script>alert('xss')</script>"


class TestHtmlBasics(unittest.TestCase):
    def test_document_structure(self):
        html = render_html(sample_result())
        self.assertTrue(html.lstrip().lower().startswith("<!doctype html>"))
        self.assertIn("Diagnose. Improve. Stand Out.", html)
        self.assertIn("Octo Cat", html)
        self.assertIn("@octocat", html)
        self.assertIn("demo", html)
        self.assertIn("not a measure of developer skill", html)

    def test_csp_present_and_restrictive(self):
        html = render_html(sample_result())
        self.assertIn('http-equiv="Content-Security-Policy"', html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("base-uri 'none'", html)
        self.assertIn("form-action 'none'", html)

    def test_no_external_assets(self):
        html = render_html(sample_result())
        self.assertNotIn("src=", html)
        self.assertNotIn("<link", html)
        self.assertNotIn("@import", html)
        self.assertNotIn("url(http", html)
        self.assertNotIn("<img", html)

    def test_avatar_url_never_embedded(self):
        result = sample_result()
        avatar = result["profile"]["avatar_url"]
        self.assertTrue(avatar)
        html = render_html(result)
        self.assertNotIn(avatar, html)
        self.assertNotIn("avatars.example.com", html)
        # Initials avatar instead.
        self.assertIn('class="avatar"', html)
        self.assertIn(">OC<", html)

    def test_empty_result_renders(self):
        for result in ({}, minimal_result()):
            html = render_html(result)
            self.assertIn("<!DOCTYPE html>", html)
            self.assertIn("Content-Security-Policy", html)

    def test_unicode_preserved(self):
        result = minimal_result()
        result["profile"]["name"] = "अभिषेक 🚀"
        result["profile"]["bio"] = "café — naïve"
        html = render_html(result)
        self.assertIn("अभिषेक", html)
        self.assertIn("café", html)

    def test_bad_result_sections(self):
        html = render_html(bad_result())
        self.assertIn("bad", html)
        self.assertIn("Recommendations", html)
        self.assertIn("7-day", html)


class TestHtmlEscaping(unittest.TestCase):
    def test_script_payload_escaped_everywhere(self):
        result = sample_result()
        result["profile"]["name"] = PAYLOAD
        result["profile"]["bio"] = PAYLOAD
        result["profile"]["location"] = PAYLOAD
        result["repositories"][0]["description"] = PAYLOAD
        result["repositories"][0]["topics"] = [PAYLOAD]
        result["recommendations"][0]["title"] = PAYLOAD
        result["recommendations"][0]["evidence"] = PAYLOAD
        html = render_html(result)
        self.assertNotIn(PAYLOAD, html)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)

    def test_attribute_breakout_escaped(self):
        result = sample_result()
        result["repositories"][0]["name"] = 'x" onmouseover="alert(1)'
        result["profile"]["name"] = '"><svg onload=alert(1)>'
        html = render_html(result)
        self.assertNotIn('onmouseover="alert(1)"', html)
        self.assertNotIn("<svg onload", html)
        self.assertIn("&quot;", html)

    def test_javascript_and_data_urls_rejected(self):
        result = sample_result()
        result["profile"]["website"] = "javascript:alert(1)"
        result["profile"]["social_links"] = [
            "javascript:alert(2)", "data:text/html,<script>alert(3)</script>"]
        result["repositories"][0]["url"] = "javascript:alert(4)"
        result["repositories"][0]["homepage"] = "JaVaScRiPt:alert(5)"
        result["recommendations"][0]["docs_url"] = "javascript:alert(6)"
        html = render_html(result)
        self.assertNotIn('href="javascript:', html.lower())
        self.assertNotIn('href="data:', html.lower())
        # Rejected URLs never become links; at most the website field
        # remains as inert text. Social/homepage/docs payloads vanish.
        for payload in ("alert(2)", "alert(3)", "alert(4)", "alert(5)",
                        "alert(6)"):
            self.assertNotIn(payload, html)

    def test_safe_url_rules(self):
        self.assertEqual(
            safe_url("https://example.com/x"), "https://example.com/x")
        self.assertEqual(safe_url("http://example.com"), "http://example.com")
        for bad in ("javascript:alert(1)", "data:text/html,x",
                    "//example.com", "example.com", "",
                    'https://example.com/"onclick="x', None, 42):
            self.assertIsNone(safe_url(bad), bad)

    def test_legit_links_kept_with_noopener(self):
        html = render_html(sample_result())
        self.assertIn('href="https://github.com/octocat/demo"', html)
        self.assertIn('rel="noopener noreferrer"', html)


if __name__ == "__main__":
    unittest.main()
