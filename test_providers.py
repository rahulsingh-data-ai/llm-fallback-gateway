import os
import unittest
from unittest.mock import patch
import httpx
from providers import complete, Rejected, Unavailable


class AdapterTests(unittest.TestCase):
    def test_adapter_contracts(self):
        cases = [
            ("openai", {"choices":[{"message":{"content":"ready"}}]}, "max_completion_tokens"),
            ("anthropic", {"content":[{"type":"text","text":"ready"}]}, "max_tokens"),
            ("ollama", {"message":{"content":"ready"}}, "options"),
        ]
        for name, result, field in cases:
            with self.subTest(name=name), patch.dict(os.environ, {f"{name.upper()}_MODEL":"test",
                    f"{name.upper()}_API_KEY":"local-test"}), patch(
                    "providers.httpx.post", return_value=httpx.Response(200,json=result)) as post:
                self.assertEqual(complete(name,"check"), "ready")
                payload = post.call_args.kwargs["json"]
                self.assertEqual(payload["messages"], [{"role":"user","content":"check"}])
                self.assertIn(field,payload)

    def test_retry_and_stop_conditions(self):
        for status, error in [(429,Unavailable),(503,Unavailable),(403,Rejected),(400,Rejected)]:
            with self.subTest(status=status), patch.dict(os.environ, {"OLLAMA_MODEL":"test"}), patch(
                    "providers.httpx.post", return_value=httpx.Response(status)), self.assertRaises(error):
                complete("ollama","check")
