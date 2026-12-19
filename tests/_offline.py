"""
Importing this module makes any REAL network call from a unit test fail at once, as an ordinary
requests.ConnectionError (the same thing an offline machine would raise), instead of silently reaching Cloudflare, AI Horde, Meta or Google from inside the pre-flight tests. Tests that need HTTP mock requests.get/post/request
themselves; those mocks replace the module-level functions and are unaffected by this guard.
"""
import requests


def _blocked(self, method, url, *args, **kwargs):
    raise requests.ConnectionError(f"unit tests never touch the network ({method} {url})")


requests.sessions.Session.request = _blocked


def _no_speech_service(*args, **kwargs):
    raise ConnectionError("unit tests never touch the network (Edge TTS)")


try:                                            # edge-tts speaks over a websocket (aiohttp), which the requests guard above does not see.
    import edge_tts                             # On the GitHub runner it IS installed and the internet IS reachable: without this, a test
    edge_tts.Communicate.save = _no_speech_service        # that forgot to fake the voice would call Microsoft for real (slow and flaky).
    edge_tts.Communicate.stream = _no_speech_service
except ImportError:
    pass
