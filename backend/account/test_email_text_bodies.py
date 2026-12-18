from django.test import SimpleTestCase

from account.email_utils import _base_context, _render_email_bodies

TEMPLATES = (
    "email_verification",
    "email_verification_confirmation",
    "password_reset",
    "password_reset_confirmation",
)


class PlainTextEmailBodyTests(SimpleTestCase):
    """The text/plain part is not HTML: names and links must not come out as HTML entities."""

    def context(self):
        ctx = _base_context(to_email="sean@example.com", user_name="Sean O'Neil", language="en")
        ctx.update(
            verification_url="https://shop.example/verify-email?token=abc&lang=en",
            reset_url="https://shop.example/reset-password?token=abc&lang=en",
        )
        return ctx

    def test_text_bodies_are_not_html_escaped(self):
        for template in TEMPLATES:
            with self.subTest(template=template):
                text = _render_email_bodies(template, self.context())["text"]
                self.assertIn("O'Neil", text)
                self.assertNotIn("&#x27;", text)
                self.assertNotIn("&amp;", text)

    def test_html_bodies_stay_escaped(self):
        html = _render_email_bodies("password_reset", self.context())["html"]
        self.assertIn("O&#x27;Neil", html)
