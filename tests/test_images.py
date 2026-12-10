"""
The image pipeline: Pollinations -> Cloudflare Workers AI (open FLUX.1-schnell, free tier) -> Pexels -> Pixabay,
one image per SCENE (not per beat), and Shorts re-framed from the long video's images.
No network, no keys.
"""
from tests import _offline  # noqa: F401  (blocks real network access in unit tests)
import base64
import io
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image


def png_bytes(w=1024, h=1024, color=None) -> bytes:
    buf = io.BytesIO()
    Image.effect_noise((w, h), 60).convert("RGB").save(buf, "PNG")
    return buf.getvalue()


class Resp:
    def __init__(self, status=200, body=None, content=b"", headers=None, text=""):
        self.status_code, self._body, self.content, self.headers, self.text = status, body, content, headers or {}, text

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


ENV = {"CLOUDFLARE_ACCOUNT_ID": "ACC123", "CLOUDFLARE_API_TOKEN": "TOK", "POLLINATIONS_API_KEY": "", "PEXELS_API_KEY": "XK", "PIXABAY_API_KEY": "BK"}


class CloudflareTests(unittest.TestCase):
    def setUp(self):
        import src.visual_generator as vg
        self.vg = vg
        self.tmp = Path(tempfile.mkdtemp())
        self._reset()
        self.stack = [mock.patch.object(vg, "SCENES_DIR", self.tmp), mock.patch("time.sleep"), mock.patch.dict(os.environ, ENV)]
        for p in self.stack: p.start()

    def tearDown(self):
        for p in self.stack: p.stop()
        self._reset(); shutil.rmtree(self.tmp, ignore_errors=True)

    def _reset(self):
        self.vg._pollinations_off_reason = None; self.vg._cloudflare_off_reason = None
        self.vg._cloudflare_images = 0; self.vg._pollinations_notes_shown.clear()
        self.vg._horde_off_reason = None; self.vg._horde_failures = 0; self.vg._horde_waited = 0

    def _ok(self):
        return Resp(200, {"result": {"image": base64.b64encode(png_bytes()).decode()}, "success": True, "errors": []})

    def test_the_request_uses_the_account_model_token_and_only_prompt_and_steps(self):
        calls = []
        def post(url, headers=None, json=None, timeout=None):
            calls.append((url, headers, json)); return self._ok()
        with mock.patch("requests.post", side_effect=post):
            img = self.vg._cloudflare("a dark diner", 1920, 1080)
        self.assertEqual(img.size, (1024, 1024))
        url, headers, body = calls[0]
        self.assertEqual(url, "https://api.cloudflare.com/client/v4/accounts/ACC123/ai/run/@cf/black-forest-labs/flux-1-schnell")
        self.assertEqual(headers, {"Authorization": "Bearer TOK"})
        self.assertEqual(body, {"prompt": "a dark diner", "steps": 4}, "no width/height: the model returns a fixed-size square")

    def test_raw_image_responses_and_json_without_result_wrapper_are_both_understood(self):
        with mock.patch("requests.post", return_value=Resp(200, content=png_bytes(), headers={"Content-Type": "image/png"})):
            self.assertIsNotNone(self.vg._cloudflare("x", 100, 100))
        with mock.patch("requests.post", return_value=Resp(200, {"image": base64.b64encode(png_bytes()).decode()})):
            self.assertIsNotNone(self.vg._cloudflare("x", 100, 100))
        with mock.patch("requests.post", return_value=Resp(200, {"result": {"image": "!!notbase64!!"}}, text="bad")):
            self.assertIsNone(self.vg._cloudflare("x", 100, 100))

    def test_without_credentials_nothing_is_requested(self):
        with mock.patch.dict(os.environ, {"CLOUDFLARE_API_TOKEN": ""}), mock.patch("requests.post", side_effect=AssertionError("no request")):
            self.assertIsNone(self.vg._cloudflare("x", 100, 100))

    def test_a_rejected_token_switches_it_off_for_the_rest_of_the_run(self):
        n = {"calls": 0}
        def post(*a, **k):
            n["calls"] += 1; return Resp(403, {"errors": [{"code": 10000, "message": "Authentication error"}]})
        with mock.patch("requests.post", side_effect=post):
            self.assertIsNone(self.vg._cloudflare("x", 100, 100)); self.assertIsNone(self.vg._cloudflare("y", 100, 100))
        self.assertEqual(n["calls"], 1)
        self.assertIn("403", self.vg._cloudflare_off_reason)

    def test_the_daily_free_allowance_running_out_switches_it_off(self):
        n = {"calls": 0}
        def post(*a, **k):
            n["calls"] += 1
            return Resp(429, {"errors": [{"code": 4006, "message": "you have used up your daily free allocation of 10,000 neurons"}]})
        with mock.patch("requests.post", side_effect=post):
            self.assertIsNone(self.vg._cloudflare("x", 100, 100)); self.assertIsNone(self.vg._cloudflare("y", 100, 100))
        self.assertEqual(n["calls"], 1); self.assertIn("allowance", self.vg._cloudflare_off_reason)

    def test_a_plain_rate_limit_waits_and_retries_once(self):
        replies = iter([Resp(429, {"errors": [{"code": 2001, "message": "Rate limited"}]}, headers={"Retry-After": "7"}), self._ok()])
        sleeps = []
        with mock.patch("requests.post", side_effect=lambda *a, **k: next(replies)), mock.patch("time.sleep", side_effect=sleeps.append):
            self.assertIsNotNone(self.vg._cloudflare("x", 100, 100))
        self.assertIn(7, sleeps)

    def test_the_chain_goes_pollinations_then_cloudflare_before_any_stock_photo(self):
        order = []
        def get(url, params=None, headers=None, timeout=None):
            order.append("stock:" + url.split("/")[2]); return Resp(500)
        def post(*a, **k):
            order.append("cloudflare"); return self._ok()
        with mock.patch("requests.get", side_effect=get), mock.patch("requests.post", side_effect=post):
            path = self.vg.generate_scene_image("old farmhouse porch light", 7, 640, 360)
        self.assertEqual(order, ["cloudflare"], "FLUX answered, so Pexels/Pixabay were never asked")
        with Image.open(path) as im: self.assertEqual(im.size, (640, 360))

    def test_when_cloudflare_is_down_the_stock_photos_still_answer(self):
        def get(url, params=None, headers=None, timeout=None):
            if "pexels.com/v1/search" in url: return Resp(200, {"photos": [{"src": {"large2x": "https://cdn/p.jpg"}}]})
            return Resp(200, content=png_bytes(400, 300))
        with mock.patch("requests.get", side_effect=get), mock.patch("requests.post", return_value=Resp(500, text="boom")):
            path = self.vg.generate_scene_image("x", 8, 320, 180)
        self.assertTrue(path.exists())

    def test_the_uncropped_original_is_kept_and_shorts_are_reframed_from_it(self):
        with mock.patch("requests.post", return_value=self._ok()), mock.patch("requests.get", return_value=Resp(500)):
            path = self.vg.generate_scene_image("scene", 9, 1280, 720)
        with Image.open(path) as im: self.assertEqual(im.size, (1280, 720))
        src = path.with_name("scene9_src.jpg")
        with Image.open(src) as im: self.assertEqual(im.size, (1024, 1024), "the full square is kept")
        out = self.vg.reframe_image(path, 720, 1280, self.tmp / "vertical.jpg")
        with Image.open(out) as im: self.assertEqual(im.size, (720, 1280))
        # a vertical crop of the SQUARE original keeps 56% of its width; of the 16:9 frame it would keep only 32%
        lone = self.tmp / "lone.jpg"; Image.new("RGB", (640, 360), (9, 9, 9)).save(lone)
        out2 = self.vg.reframe_image(lone, 180, 320, self.tmp / "v2.jpg")
        with Image.open(out2) as im: self.assertEqual(im.size, (180, 320)), "falls back to the picture itself when there is no _src file"


class HordeTests(unittest.TestCase):
    """AI Horde: free, anonymous (key 0000000000), open Stable Diffusion on volunteers' GPUs."""

    def setUp(self):
        import src.visual_generator as vg
        self.vg = vg
        self.tmp = Path(tempfile.mkdtemp())
        self._reset()
        self.stack = [mock.patch.object(vg, "SCENES_DIR", self.tmp), mock.patch("time.sleep"),
                      mock.patch.dict(os.environ, {"CLOUDFLARE_ACCOUNT_ID": "", "CLOUDFLARE_API_TOKEN": "", "POLLINATIONS_API_KEY": "",
                                                   "PEXELS_API_KEY": "XK", "PIXABAY_API_KEY": "BK", "AI_HORDE_API_KEY": ""})]
        for p in self.stack: p.start()

    def tearDown(self):
        for p in self.stack: p.stop()
        self._reset(); shutil.rmtree(self.tmp, ignore_errors=True)

    def _reset(self):
        self.vg._pollinations_off_reason = None; self.vg._cloudflare_off_reason = None; self.vg._pollinations_notes_shown.clear()
        self.vg._horde_off_reason = None; self.vg._horde_failures = 0; self.vg._horde_waited = 0

    def _net(self, *, check=None, gens=None, submit=None, calls=None):
        """Fake requests.post/get/delete for one Horde job."""
        calls = calls if calls is not None else []
        check = list(check or [{"done": True}])
        def post(url, headers=None, json=None, timeout=None):
            calls.append(("POST", url, headers, json)); return submit or Resp(202, {"id": "JOB1"})
        def get(url, params=None, headers=None, timeout=None):
            calls.append(("GET", url, headers, None))
            if "/generate/check/" in url: return Resp(200, check.pop(0) if len(check) > 1 else check[0])
            if "/generate/status/" in url: return Resp(200, {"generations": gens if gens is not None else [{"img": "https://r2.example/img.webp", "censored": False, "model": "SD", "state": "ok"}]})
            return Resp(200, content=png_bytes(576, 576))                         # the image download
        def delete(url, headers=None, timeout=None):
            calls.append(("DELETE", url, headers, None)); return Resp(200, {})
        return post, get, delete, calls

    def _run(self, post, get, delete, prompt="a dark diner at night"):
        with mock.patch("requests.post", side_effect=post), mock.patch("requests.get", side_effect=get), mock.patch("requests.delete", side_effect=delete):
            return self.vg._horde(prompt, 1920, 1080)

    def test_a_job_is_submitted_polled_and_downloaded_anonymously(self):
        post, get, delete, calls = self._net(check=[{"done": False, "queue_position": 3}, {"done": False}, {"done": True}])
        img = self._run(post, get, delete)
        self.assertEqual(img.size, (576, 576))
        method, url, headers, body = calls[0]
        self.assertEqual((method, url), ("POST", "https://aihorde.net/api/v2/generate/async"))
        self.assertEqual(headers["apikey"], "0000000000", "anonymous: no signup, no secret")
        self.assertEqual((body["params"]["width"], body["params"]["height"], body["params"]["n"]), (576, 576, 1), "anonymous limit is 580x580")
        self.assertIs(body["nsfw"], False); self.assertIn(" ### ", body["prompt"]); self.assertTrue(body["prompt"].startswith("a dark diner at night"))
        self.assertEqual(sum(1 for c in calls if "/generate/check/" in c[1]), 3, "polled until done")

    def test_a_registered_key_is_used_when_provided(self):
        post, get, delete, calls = self._net()
        with mock.patch.dict(os.environ, {"AI_HORDE_API_KEY": "REGKEY"}):
            self._run(post, get, delete)
        self.assertEqual(calls[0][2]["apikey"], "REGKEY")

    def test_a_censored_or_empty_result_is_a_prompt_problem_not_an_outage(self):
        post, get, delete, _ = self._net(gens=[{"img": "x", "censored": True, "state": "censored"}])
        for _ in range(5):
            self.assertIsNone(self._run(post, get, delete))
        self.assertIsNone(self.vg._horde_off_reason, "censored prompts never switch the source off")

    def test_a_job_stuck_in_the_queue_is_cancelled_and_three_failures_switch_it_off(self):
        post, get, delete, calls = self._net(check=[{"done": False, "queue_position": 40}])
        for _ in range(3):
            self.assertIsNone(self._run(post, get, delete))
        self.assertEqual(sum(1 for c in calls if c[0] == "DELETE"), 3, "every abandoned job is cancelled so it frees the queue")
        self.assertIn("3 failed images in a row", self.vg._horde_off_reason)
        before = len(calls)
        self.assertIsNone(self._run(post, get, delete)); self.assertEqual(len(calls), before, "switched off: nothing is requested any more")

    def test_an_unservable_or_faulted_job_fails_fast(self):
        for check in ({"done": False, "is_possible": False}, {"done": False, "faulted": True}):
            self._reset()
            post, get, delete, calls = self._net(check=[check])
            self.assertIsNone(self._run(post, get, delete))
            self.assertEqual(sum(1 for c in calls if "/generate/check/" in c[1]), 1)

    def test_a_refused_key_or_size_switches_it_off_but_a_refused_prompt_does_not(self):
        post, get, delete, _ = self._net(submit=Resp(403, text="anonymous users cannot request this"))
        self.assertIsNone(self._run(post, get, delete)); self.assertIn("403", self.vg._horde_off_reason)
        self._reset()
        post, get, delete, _ = self._net(submit=Resp(400, text="prompt unacceptable"))
        self.assertIsNone(self._run(post, get, delete)); self.assertIsNone(self.vg._horde_off_reason)

    def test_total_waiting_is_capped_for_the_run(self):
        post, get, delete, _ = self._net(check=[{"done": False}])
        with mock.patch.object(self.vg, "AI_HORDE_MAX_TOTAL_SEC", 400):
            self._run(post, get, delete)                                           # waits AI_HORDE_MAX_WAIT_SEC (240 s) and fails
            self._run(post, get, delete)                                           # now > 400 s in total
        self.assertIn("spent waiting", self.vg._horde_off_reason or "")

    def test_the_chain_reaches_the_horde_before_any_stock_photo(self):
        post, get, delete, calls = self._net()
        stock = []
        def get2(url, params=None, headers=None, timeout=None):
            if "pexels" in url or "pixabay" in url: stock.append(url)
            return get(url, params=params, headers=headers, timeout=timeout)
        with mock.patch("requests.post", side_effect=post), mock.patch("requests.get", side_effect=get2), mock.patch("requests.delete", side_effect=delete):
            path = self.vg.generate_scene_image("old farmhouse", 3, 640, 360)
        self.assertEqual(stock, [], "an AI image existed, so no stock photo was requested")
        with Image.open(path) as im: self.assertEqual(im.size, (640, 360))
        self.assertTrue(path.with_name("scene3_src.jpg").exists())


class SceneReuseTests(unittest.TestCase):
    def _items(self, scene_ids):
        return [{"beat": {"type": "narration", "speaker": "narrator", "text": f"b{i}", "visual_description": f"scene {sid} view {i}", "scene_id": sid}}
                for i, sid in enumerate(scene_ids)]

    def test_beats_of_one_scene_share_an_image_up_to_the_limit(self):
        from src.story_pipeline import image_groups
        self.assertEqual(image_groups(self._items([1, 1, 1, 2, 2, 3, 3, 3, 3, 3]), hook_seconds=0), [[0, 1, 2], [3, 4], [5, 6, 7], [8, 9]])
        self.assertEqual(image_groups(self._items([None, None, 1, None]), hook_seconds=0), [[0], [1], [2], [3]], "no scene id -> one image per beat")
        self.assertEqual(image_groups([]), [])

    def test_a_story_over_the_image_budget_merges_neighbouring_scenes_and_keeps_every_beat(self):
        from src.story_pipeline import image_groups
        from src.config import IMAGE_BUDGET_PER_EPISODE
        items = self._items(list(range(70)))                                  # 70 tiny beats, every one its own scene
        groups = image_groups(items, IMAGE_BUDGET_PER_EPISODE, hook_seconds=0)
        self.assertEqual(len(groups), IMAGE_BUDGET_PER_EPISODE)
        self.assertEqual([i for g in groups for i in g], list(range(70)), "order kept, nothing lost")
        self.assertTrue(all(g == list(range(g[0], g[0] + len(g))) for g in groups), "groups are contiguous")
        self.assertLessEqual(max(len(g) for g in groups), 3, "merging spreads evenly instead of one huge group")
        self.assertEqual(len(image_groups(self._items(list(range(10))), 45, hook_seconds=0)), 10, "under budget: untouched")
        self.assertLessEqual(IMAGE_BUDGET_PER_EPISODE * 173 + 173, 10_000, "an episode + its thumbnail fit in the free daily neurons")

    def test_one_image_is_generated_per_scene_group_and_every_beat_gets_one(self):
        import src.story_pipeline as sp
        items = self._items([1, 1, 1, 1, 2, 3, 3])
        calls = []
        def gen(prompt, n, w, h):
            calls.append((prompt, n)); return Path(f"/tmp/img_{n}.jpg")
        with mock.patch.object(sp, "generate_scene_image", side_effect=gen), mock.patch.object(sp, "IMAGE_HOOK_SECONDS", 0):
            paths = sp.attach_images(items, 640, 360, appearances=None)
        self.assertEqual(len(calls), 4, "4 images for 7 beats: [1,1,1] [1] [2] [3,3]")
        self.assertEqual([p.name for p in paths], ["img_1.jpg"] * 3 + ["img_2.jpg", "img_3.jpg", "img_4.jpg", "img_4.jpg"])
        self.assertIn("scene 1 view 0", calls[0][0], "the prompt comes from the group's FIRST beat")

    def test_the_first_minute_changes_picture_every_beat_and_is_never_merged_away(self):
        from src.story_pipeline import image_groups
        items = self._items([1] * 6 + [2] * 6 + list(range(3, 40)))
        for it in items: it["duration"] = 12.0                                   # 5 beats = the first 60 seconds
        groups = image_groups(items, max_images=12)
        self.assertEqual(groups[:5], [[0], [1], [2], [3], [4]], "every beat of the first minute has its own picture")
        self.assertEqual([i for g in groups for i in g], list(range(len(items))))
        self.assertLessEqual(len(groups), 12 + 0, "the rest was merged to fit the budget")
        self.assertEqual(groups[:5], [[0], [1], [2], [3], [4]])
        # after the hook, a scene shares its picture again
        plain = image_groups(self._items([1, 1, 1, 2, 2, 2, 2]) , hook_seconds=0)
        self.assertEqual(plain, [[0, 1, 2], [3, 4, 5], [6]])
        for it in (items := self._items([1, 1, 1, 1, 1, 1, 1, 1])): it["duration"] = 30.0
        self.assertEqual(image_groups(items)[:2], [[0], [1]], "60 s = two 30-second beats: both are 'hook'")
        self.assertEqual(image_groups(items)[2], [2, 3, 4], "then the scene's beats share a picture")

    def test_a_failed_scene_reuses_its_neighbour_and_total_failure_raises(self):
        import src.story_pipeline as sp
        items = self._items([1, 2, 3])
        def gen(prompt, n, w, h):
            if str(n) == "2": raise RuntimeError("all sources failed")
            return Path(f"/tmp/i{n}.jpg")
        with mock.patch.object(sp, "generate_scene_image", side_effect=gen):
            self.assertEqual([p.name for p in sp.attach_images(items, 64, 36)], ["i1.jpg", "i1.jpg", "i3.jpg"])  # (no durations: all 3 beats are "hook" beats)
        with mock.patch.object(sp, "generate_scene_image", side_effect=RuntimeError("down")):
            with self.assertRaises(RuntimeError): sp.attach_images(items, 64, 36)

    def test_the_writer_gives_every_model_beat_a_scene_id_and_split_pieces_share_it(self):
        from src.story_writer import _normalize_story
        long_text = " ".join(["The porch light flickered twice before the old house fell silent again."] * 6)
        story = {"characters": [{"name": "Sarah", "gender": "female"}],
                 "beats": [{"type": "narration", "text": long_text, "visual_description": "porch"},
                           {"type": "dialogue", "speaker": "Sarah", "text": "Who is there?", "visual_description": "face"},
                           {"type": "narration", "text": "Silence.", "visual_description": "door"}]}
        _normalize_story(story)
        ids = [b["scene_id"] for b in story["beats"]]
        self.assertGreater(ids.count(1), 1, "the long beat was split into several pieces")
        self.assertEqual(sorted(set(ids)), [1, 2, 3]); self.assertEqual(ids, sorted(ids))

    def test_shorts_take_their_pictures_from_the_long_video_without_generating_any(self):
        import src.story_shorts as ss
        tmp = Path(tempfile.mkdtemp())
        try:
            long_imgs = []
            for i in range(3):
                p = tmp / f"scene{i}.jpg"; Image.new("RGB", (1280, 720), (i * 40, 20, 60)).save(p); long_imgs.append(p)
            items = [{"beat": {"type": "narration", "speaker": "narrator", "text": "t", "elements": [], "emotion": ""}, "duration": 9.0,
                      "words": [], "audio": None, "image": long_imgs[i]} for i in range(3)]
            seen = {}
            def fake_render(its, images, w, h, slug, *, is_short, ass_name, end_cta=None):
                seen["images"], seen["size"] = images, (w, h); return tmp / "out.mp4", {}
            with mock.patch.object(ss, "SCENES_DIR", tmp), mock.patch.object(ss, "render_video", side_effect=fake_render), \
                    mock.patch("src.visual_generator.generate_scene_image", side_effect=AssertionError("a Short must not generate images")), \
                    mock.patch("src.story_pipeline.generate_scene_image", side_effect=AssertionError("a Short must not generate images")):
                ss.build_story_short({"items": items, "slug": "s"}, [0, 1, 2], 1, "hook", "cta")
            self.assertEqual(seen["size"], (ss.SHORT_WIDTH, ss.SHORT_HEIGHT))
            for img in seen["images"]:
                with Image.open(img) as im: self.assertEqual(im.size, (ss.SHORT_WIDTH, ss.SHORT_HEIGHT))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
