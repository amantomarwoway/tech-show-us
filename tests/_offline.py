"""
Importing this module makes any REAL network call from a unit test fail at once, as an ordinary
requests.ConnectionError (the same thing an offline machine would raise), instead of silently reaching Pollinations,
Cloudflare, AI Horde, Meta or Google from inside the pre-flight tests. Tests that need HTTP mock requests.get/post/request
themselves; those mocks replace the module-level functions and are unaffected by this guard.
"""
import requests


def _blocked(self, method, url, *args, **kwargs):
    raise requests.ConnectionError(f"unit tests never touch the network ({method} {url})")


requests.sessions.Session.request = _blocked
