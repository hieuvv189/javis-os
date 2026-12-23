"""Bundled plugin zalo-oa-posts: articles on a Zalo Official Account.

    python tests/run.py zalo_oa_posts

No network: `_call` and the token are faked. Covers: the four tools and their min_mode, the
create -> verify flow, the image check (PNG or over 1 MB is refused), the checks that run BEFORE Zalo is called (Zalo locks the OA for a while
after a few failed creates), the description Zalo requires, text escaping, video upload waiting
for status 1, vault-only file access, and picking the OA when there are several.
"""
from _paths import ROOT, SERVER  # noqa: E402,F401
import asyncio
import importlib.util
import json
import os
import tempfile
import types
from pathlib import Path

os.environ.setdefault("JAVIS_STATE_DIR", tempfile.mkdtemp(prefix="javis-oaposts-"))

_fails = []
def check(n, c):
    print(("ok  " if c else "FAIL ") + n)
    if not c: _fails.append(n)


spec = importlib.util.spec_from_file_location("zalo_oa_posts_test", str(ROOT / "system" / "plugins" / "zalo-oa-posts" / "plugin.py"))
p = importlib.util.module_from_spec(spec)
spec.loader.exec_module(p)


class _Ctx:
    def __init__(self): self.tools = {}
    def register_tool(self, name, description, handler, schema=None, min_mode="readonly", check_fn=None, **k):
        self.tools[name] = {"min_mode": min_mode, "schema": schema}


c = _Ctx(); p.register(c)
check("4 tools", set(c.tools) == {"zalo_oa_posts", "zalo_oa_post_article", "zalo_oa_post_video", "zalo_oa_post_remove"})
check("listing is readonly, the rest full", c.tools["zalo_oa_posts"]["min_mode"] == "readonly"
      and all(c.tools[n]["min_mode"] == "full" for n in ("zalo_oa_post_article", "zalo_oa_post_video", "zalo_oa_post_remove")))

ACC = [{"id": "acc_1", "label": "Shop OA"}]
p._accounts = lambda: list(ACC)
async def _tok(acc): return "TOK", ""
p._token = _tok
async def _nosleep(s): return None
p.asyncio = types.SimpleNamespace(sleep=_nosleep)

calls = []
script = {}
async def fake_call(method, ep, tok, **kw):
    calls.append((method, ep, kw))
    r = script.get(ep)
    return r.pop(0) if isinstance(r, list) else (r or {"error": 0, "data": {}})
p._call = fake_call

run = lambda co: asyncio.run(co)
COVER = "https://cdn.example/c.jpg"

heads = {}
async def fake_head(url):
    return heads.get(url, (200, "image/jpeg", 650_000))
p._head = fake_head

# ---- checks before any call ----
calls.clear()
out = run(p._article({"title": "T", "paragraphs": ["a"], "cover": "attachments/c.jpg"}))
check("cover from the vault is refused without calling Zalo", out.startswith("ERROR") and "zernio" in out and not calls)
out = run(p._article({"title": "", "paragraphs": ["a"], "cover": COVER}))
check("missing title is refused", out.startswith("ERROR") and not calls)

# ---- article flow ----
script.update({"create": [{"error": 0, "data": {"token": "t1"}}],
               "verify": [{"error": 0, "data": {}}, {"error": 0, "data": {"id": "A1"}}],
               "getdetail": {"error": 0, "data": {"link_view": "https://post/A1"}}})
calls.clear()
out = json.loads(run(p._article({"title": "Hi", "paragraphs": ["x < y", "two"], "cover": COVER, "hidden": True})))
body = calls[0][2]["json"]
check("article: create, verify until an id, link returned", out == {"ok": True, "id": "A1", "status": "hide", "link": "https://post/A1"})
check("article: hidden=true sends status hide", body["status"] == "hide")
check("article: description falls back to the first paragraph (Zalo needs 1-300 chars)", body["description"] == "x < y")
check("article: paragraph text is escaped", body["body"][0]["content"] == "<p>x &lt; y</p>")
check("article: cover sent as a photo URL", body["cover"] == {"cover_type": "photo", "photo_url": COVER, "status": "show"})

script["create"] = [{"error": -201, "message": "create media fail.Too many failed attempts"}]
out = run(p._article({"title": "Hi", "paragraphs": ["a"], "cover": COVER}))
check("Zalo lock is explained", out.startswith("ERROR") and "chờ vài phút" in out)

# ---- image check: Zalo fails the post at verify (-200 exchangeToken) on PNG or big images ----
PNG = "https://cdn.example/b.png"
heads[PNG] = (200, "image/png", 2_400_000)
calls.clear()
out = run(p._article({"title": "Hi", "paragraphs": ["a"], "cover": COVER, "images": [PNG]}))
check("article: a PNG body image is refused before Zalo is called", out.startswith("ERROR") and "b.png" in out and "JPG" in out and not calls)
BIG = "https://cdn.example/big.jpg"
heads[BIG] = (200, "image/jpeg", 1_800_000)
out = run(p._article({"title": "Hi", "paragraphs": ["a"], "cover": BIG}))
check("article: a JPEG over 1 MB is refused", out.startswith("ERROR") and "1.8 MB" in out and not calls)
GONE = "https://cdn.example/gone.jpg"
heads[GONE] = (404, "text/html", None)
out = run(p._article({"title": "Hi", "paragraphs": ["a"], "cover": GONE}))
check("article: a dead link is refused", out.startswith("ERROR") and "404" in out and not calls)
async def boom(url): raise OSError("offline")
p._head = boom
script.update({"create": [{"error": 0, "data": {"token": "t3"}}], "verify": [{"error": 0, "data": {"id": "A3"}}]})
out = json.loads(run(p._article({"title": "Hi", "paragraphs": ["a"], "cover": COVER})))
check("article: an unreachable HEAD does not block (Zalo may still reach it)", out["id"] == "A3")
p._head = fake_head
check("exchangeToken error points at the image fix",
      "JPG dưới 1 MB" in p._zerr({"error": -200, "message": "Upload media failed:Internal error processing exchangeToken"}))

# ---- video ----
vault = Path(tempfile.mkdtemp()); (vault / "v.mp4").write_bytes(b"0000")
outside = Path(tempfile.mkdtemp()) / "x.mp4"; outside.write_bytes(b"1")
cctx = types.SimpleNamespace(vault_root=str(vault))
calls.clear()
out = run(p._video({"title": "V", "video": "v.mp4", "cover": PNG}, cctx))
check("video: PNG avatar refused before the upload", out.startswith("ERROR") and "b.png" in out and not calls)
calls.clear()
out = run(p._video({"title": "V", "video": str(outside), "cover": COVER}, cctx))
check("video outside the vault is refused", out.startswith("ERROR") and not any(e == "upload_video/preparevideo" for _, e, _ in calls))
script.update({"upload_video/preparevideo": [{"error": 0, "data": {"token": "vt"}}],
               "upload_video/verify": [{"error": 0, "data": {"status": 3, "video_id": "V1"}},
                                       {"error": 0, "data": {"status": 1, "video_id": "V1"}}],
               "create": [{"error": 0, "data": {"token": "t2"}}],
               "verify": [{"error": 0, "data": {"id": "B1"}}]})
calls.clear()
out = json.loads(run(p._video({"title": "V", "video": "v.mp4", "cover": COVER}, cctx)))
vbody = [k["json"] for m, e, k in calls if e == "create"][0]
check("video: waits for status 1, then creates the post", out["id"] == "B1" and out["video_id"] == "V1"
      and sum(1 for _, e, _ in calls if e == "upload_video/verify") == 2)
check("video: post uses video_id, avatar and a description", vbody["video_id"] == "V1" and vbody["avatar"] == COVER and vbody["description"] == "V")

# ---- picking the OA ----
ACC.append({"id": "acc_2", "label": "Other OA"})
out = run(p._list({}))
check("several OAs: must name one", out.startswith("ERROR") and "acc_2" in out)
script["getslice"] = {"error": 0, "data": {"medias": [{"id": "A1", "title": "Hi", "status": "show", "secret": "x"}]}}
out = json.loads(run(p._list({"oa": "other oa"})))
check("several OAs: pick by name; listing keeps known fields only", out["oa"] == "Other OA" and "secret" not in out["posts"][0])

if _fails:
    print(f"\n{len(_fails)} FAIL"); raise SystemExit(1)
print("\nall ok")
