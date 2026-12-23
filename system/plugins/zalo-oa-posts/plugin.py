"""Bundled plugin: articles on a Zalo Official Account.

Calls openapi.zalo.me with the access token of a Zalo OA channel account (the one on the Chatbot
page). Tokens rotate, so they only ever come from `zalo_oa_bot.KEEPER`, which saves every new pair.

The flow below was checked against a real OA on 2026-12-10 (the Zalo docs pages render with
JavaScript and could not be read):
  - article/create answers {"data": {"token"}}; article/verify {"token"} turns it into {"data": {"id"}}.
  - A normal article needs a cover: {"cover_type": "photo", "photo_url": <public URL>}. Without one
    Zalo answers -201 "cover value is invalid". There is no API that uploads a cover photo
    (article/upload_image is -209), so the cover has to be a public link already.
  - Video: article/upload_video/preparevideo (multipart field "file") gives a token;
    GET article/upload_video/verify with header "token" gives video_id and status (3 converting,
    1 done). A video article is then {"type": "video", "video_id", "avatar": <public URL>}.
  - Several failed creates in a row make Zalo refuse for a while ("Too many failed attempts"),
    so the arguments are checked here before anything is sent.
  - description is required, 1 to 300 characters (-201 otherwise): the first paragraph, or the
    title for a video, stands in when none is given.
  - Images Zalo fetches from a link (cover, body images, video avatar): every PNG of 1.7-2.5 MB
    failed at verify with -200 "Upload media failed: Internal error processing exchangeToken",
    while JPEGs around 650 KB went through (about 45 real posts, 2026-12-14 to 2026-12-23). So each
    link is checked with a HEAD request first and a PNG or anything over 1 MB is refused.
"""
from __future__ import annotations

import asyncio
import json

API = "https://openapi.zalo.me/v2.0/article/"
CHANNEL = "zalo_oa"


def _accounts():
    try:
        import channel_accounts
        return [a for a in channel_accounts.list_accounts(CHANNEL) if a.get("id")]
    except Exception:
        return []


def _check():
    if not _accounts():
        return ("Chưa nối Zalo OA nào. Vào trang Chatbot, tab Tài khoản bot, thêm tài khoản Zalo OA "
                "rồi gọi lại tool này.")
    return None


def _pick(args):
    """(account, error). One OA: that one. Several: match `oa` against id or name."""
    accs = _accounts()
    want = str(args.get("oa") or "").strip().lower()
    if want:
        hit = [a for a in accs if want in (str(a.get("id", "")).lower(), str(a.get("label") or a.get("name") or "").lower())
               or want in str(a.get("label") or a.get("name") or "").lower()]
        if len(hit) == 1:
            return hit[0], None
    elif len(accs) == 1:
        return accs[0], None
    names = ", ".join(f"{a.get('label') or a.get('name') or ''} ({a['id']})" for a in accs)
    return None, "ERROR: chọn OA bằng tham số oa. Đang có: " + (names or "(không có)")


async def _token(acc):
    import zalo_oa_bot
    tok, _, err = await zalo_oa_bot.KEEPER.access_token(acc["id"])
    return tok, err


def _is_url(s):
    s = str(s or "").strip()
    return s.startswith("https://") or s.startswith("http://")


def _need_public(name, value):
    if _is_url(value):
        return None
    return (f"ERROR: {name} phải là link ảnh công khai http(s). Zalo không nhận file tải thẳng lên làm "
            "bìa. Ảnh nằm trong vault: đưa lên trước bằng zernio media_get_media_presigned_url (PUT file "
            "vào uploadUrl), rồi dùng publicUrl ở đây.")


MAX_IMAGE = 1_000_000


def _zerr(d):
    if not isinstance(d, dict):
        return "Zalo trả về dữ liệu lạ."
    msg = f"Zalo báo lỗi {d.get('error')}: {d.get('message')}"
    if "Too many failed" in str(d.get("message")):
        msg += ". Zalo đang tạm khoá vì thử sai nhiều lần, chờ vài phút rồi thử lại."
    if "exchangeToken" in str(d.get("message")):
        msg += (". Lỗi này đi kèm ảnh PNG hoặc ảnh trên 1 MB: đổi bìa, ảnh trong bài và ảnh đại diện "
                "video sang JPG dưới 1 MB rồi đăng lại.")
    return msg


async def _head(url):
    """(status, content-type, size or None) of a public link."""
    import httpx
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0), follow_redirects=True) as c:
        r = await c.head(url)
    size = r.headers.get("content-length")
    return r.status_code, r.headers.get("content-type", "").lower(), int(size) if str(size or "").isdigit() else None


async def _check_images(urls):
    """None when every link is a JPEG-like image under 1 MB, else the ERROR text.

    Zalo downloads these itself and fails the post at verify when one is a PNG or a big file.
    A link this server cannot reach is let through: Zalo may still reach it."""
    for u in urls:
        try:
            st, ctype, size = await _head(u)
        except Exception:
            continue
        name = u.split("?")[0].rsplit("/", 1)[-1]
        if st >= 400:
            return f"ERROR: link ảnh {name} không mở được (HTTP {st}). Tải ảnh lên lại rồi dùng link mới."
        png = "png" in ctype or name.lower().endswith(".png")
        if png or (size or 0) > MAX_IMAGE:
            what = "là PNG" if png else "nặng"
            mb = f" {size / 1_000_000:.1f} MB" if size else ""
            return (f"ERROR: ảnh {name} {what}{mb}. Zalo không đăng được bài có ảnh PNG hay ảnh trên 1 MB "
                    "(báo -200 exchangeToken). Đổi sang JPG dưới 1 MB (vd ffmpeg -i a.png -q:v 3 a.jpg), "
                    "tải lên lại rồi dùng link mới. Chưa gửi gì cho Zalo.")
    return None


async def _call(method, ep, tok, **kw):
    import httpx
    headers = {"access_token": tok, **kw.pop("headers", {})}
    async with httpx.AsyncClient(timeout=httpx.Timeout(kw.pop("timeout", 60.0))) as c:
        r = await c.request(method, API + ep, headers=headers, **kw)
    try:
        return r.json()
    except Exception:
        return {"error": r.status_code, "message": r.text[:200]}


async def _publish(tok, body):
    d = await _call("POST", "create", tok, json=body)
    t = (d.get("data") or {}).get("token") if isinstance(d, dict) and d.get("error") == 0 else None
    if not t:
        return None, _zerr(d)
    last = None
    for _ in range(10):
        await asyncio.sleep(2)
        last = await _call("POST", "verify", tok, json={"token": t})
        aid = (last.get("data") or {}).get("id") if isinstance(last, dict) else None
        if aid:
            return aid, None
    return None, "Zalo đã nhận bài nhưng chưa trả mã bài. " + _zerr(last)


async def _link(tok, aid):
    d = await _call("GET", "getdetail", tok, params={"id": aid})
    return ((d or {}).get("data") or {}).get("link_view", "")


def _status(args):
    return "hide" if args.get("hidden") else "show"


async def _list(args, cctx=None):
    acc, err = _pick(args)
    if err:
        return err
    tok, err = await _token(acc)
    if not tok:
        return "ERROR: " + err
    kind = args.get("type") or "normal"
    if kind not in ("normal", "video"):
        return "ERROR: type là normal hoặc video."
    lim = max(1, min(int(args.get("limit") or 10), 50))
    d = await _call("GET", "getslice", tok, params={"offset": int(args.get("offset") or 0), "limit": lim, "type": kind})
    if d.get("error") != 0:
        return "ERROR: " + _zerr(d)
    keep = ("id", "type", "title", "status", "total_view", "total_like", "total_comment", "total_share", "create_date")
    rows = [{k: m.get(k) for k in keep} for m in (d.get("data") or {}).get("medias") or []]
    return json.dumps({"oa": acc.get("label") or acc.get("name"), "posts": rows}, ensure_ascii=False)


async def _article(args, cctx=None):
    acc, err = _pick(args)
    if err:
        return err
    title = str(args.get("title") or "").strip()
    paras = args.get("paragraphs") or []
    if isinstance(paras, str):
        paras = [p for p in paras.split("\n\n") if p.strip()]
    if not title or not paras:
        return "ERROR: cần title và paragraphs (ít nhất một đoạn)."
    bad = _need_public("cover", args.get("cover"))
    if bad:
        return bad
    for im in args.get("images") or []:
        if not _is_url(im):
            return _need_public("images", im)
    import html
    body = [{"type": "text", "content": "<p>" + html.escape(str(p).strip()).replace("\n", "<br>") + "</p>"}
            for p in paras if str(p).strip()]
    body += [{"type": "image", "url": u} for u in args.get("images") or []]
    req = {"type": "normal", "title": title[:150], "author": str(args.get("author") or acc.get("label") or "")[:50],
           "description": (str(args.get("description") or "").strip() or str(paras[0]).strip())[:300],
           "cover": {"cover_type": "photo", "photo_url": args["cover"], "status": "show"},
           "body": body, "status": _status(args), "comment": "show"}
    bad = await _check_images([args["cover"], *(args.get("images") or [])])
    if bad:
        return bad
    if _is_url(args.get("link_url")):
        req["action_link"] = {"type": "web_url", "label": str(args.get("link_label") or "Xem thêm")[:50],
                              "url": args["link_url"]}
    tok, err = await _token(acc)
    if not tok:
        return "ERROR: " + err
    aid, err = await _publish(tok, req)
    if not aid:
        return "ERROR: " + err
    return json.dumps({"ok": True, "id": aid, "status": req["status"], "link": await _link(tok, aid)}, ensure_ascii=False)


def _vault_file(ref, cctx):
    from pathlib import Path
    roots = []
    root = getattr(cctx, "vault_root", None)
    if root:
        roots.append(Path(root).resolve())
    try:
        from config import STATE_DIR
        roots.append((Path(STATE_DIR) / ".staging").resolve())
    except Exception:
        pass
    p = Path(str(ref))
    for r in roots:
        cand = (p if p.is_absolute() else r / p).resolve()
        if str(cand).startswith(str(r) + "/") and cand.is_file():
            return cand
    return None


async def _upload_video(tok, ref, cctx):
    """(video_id, error). Uploads a vault file or an http(s) URL, then waits for Zalo to convert it."""
    if _is_url(ref):
        import httpx
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0), follow_redirects=True) as c:
            r = await c.get(ref)
        if r.status_code != 200 or not r.content:
            return None, f"không tải được video từ link (HTTP {r.status_code})."
        name, data = ref.split("?")[0].rsplit("/", 1)[-1] or "video.mp4", r.content
    else:
        p = _vault_file(ref, cctx)
        if not p:
            return None, f"không thấy '{ref}' trong vault hay file vừa gửi qua khung chat."
        name, data = p.name, p.read_bytes()
    d = await _call("POST", "upload_video/preparevideo", tok, timeout=900.0,
                    files={"file": (name, data, "video/mp4")})
    t = (d.get("data") or {}).get("token") if isinstance(d, dict) and d.get("error") == 0 else None
    if not t:
        return None, _zerr(d)
    v = {}
    for _ in range(100):
        await asyncio.sleep(6)
        v = await _call("GET", "upload_video/verify", tok, headers={"token": t})
        st = (v.get("data") or {}) if isinstance(v, dict) else {}
        if st.get("video_id") and str(st.get("status")) == "1":
            return st["video_id"], None
        if v.get("error") not in (0, None) or st.get("convert_error_code"):
            return None, _zerr(v) + f" ({st.get('status_message', '')})"
    return None, "Zalo xử lý video quá 10 phút chưa xong: " + str((v.get("data") or {}).get("status_message", ""))


async def _video(args, cctx=None):
    acc, err = _pick(args)
    if err:
        return err
    title = str(args.get("title") or "").strip()
    if not title or not args.get("video"):
        return "ERROR: cần title và video."
    bad = _need_public("cover", args.get("cover")) or await _check_images([args["cover"]])
    if bad:
        return bad
    tok, err = await _token(acc)
    if not tok:
        return "ERROR: " + err
    vid, err = await _upload_video(tok, args["video"], cctx)
    if not vid:
        return "ERROR: " + err
    req = {"type": "video", "title": title[:150], "description": (str(args.get("description") or "").strip() or title)[:300],
           "video_id": vid, "avatar": args["cover"], "status": _status(args), "comment": "show"}
    aid, err = await _publish(tok, req)
    if not aid:
        return "ERROR: " + err + f" (video đã lên Zalo, video_id {vid})"
    return json.dumps({"ok": True, "id": aid, "video_id": vid, "status": req["status"],
                       "link": await _link(tok, aid)}, ensure_ascii=False)


async def _remove(args, cctx=None):
    acc, err = _pick(args)
    if err:
        return err
    aid = str(args.get("id") or "").strip()
    if not aid:
        return "ERROR: cần id bài (lấy từ zalo_oa_posts)."
    tok, err = await _token(acc)
    if not tok:
        return "ERROR: " + err
    d = await _call("POST", "remove", tok, json={"id": aid})
    return json.dumps({"ok": True, "removed": aid}) if d.get("error") == 0 else "ERROR: " + _zerr(d)


_OA = {"type": "string", "description": "Tên hoặc id OA (bỏ trống nếu chỉ có 1 OA)"}
_COVER = {"type": "string", "description": "Link ảnh bìa CÔNG KHAI http(s), JPG dưới 1 MB (PNG hay ảnh nặng làm Zalo lỗi -200). Ảnh trong vault: đổi sang JPG, đưa lên bằng zernio media_get_media_presigned_url, dùng publicUrl"}
_HIDDEN = {"type": "boolean", "description": "true = tạo bài ẩn để xem trước, chưa hiện trên OA"}


def register(ctx):
    ctx.register_tool(
        name="zalo_oa_posts", min_mode="readonly", check_fn=_check, handler=_list,
        description="Liệt kê bài trên trang Zalo OA (id, tiêu đề, trạng thái, lượt xem/thích/bình luận). type = normal hoặc video.",
        schema={"type": "object", "properties": {
            "type": {"type": "string", "enum": ["normal", "video"]},
            "limit": {"type": "integer"}, "offset": {"type": "integer"}, "oa": _OA}},
    )
    ctx.register_tool(
        name="zalo_oa_post_article", min_mode="full", check_fn=_check, handler=_article,
        description=("ĐĂNG BÀI VIẾT lên trang Zalo OA - hành động THẬT, công khai (hidden=true để tạo bài ẩn xem trước). "
                     "Cần title, paragraphs (các đoạn chữ thường, không HTML) và cover là link ảnh công khai. "
                     "images = thêm ảnh trong bài (link công khai). link_url/link_label = nút dẫn link cuối bài. "
                     "Đăng bài KHÔNG gửi tin tới người theo dõi. Trả về id và link bài."),
        schema={"type": "object", "properties": {
            "title": {"type": "string", "description": "Tiêu đề (tối đa 150 ký tự)"},
            "paragraphs": {"type": "array", "items": {"type": "string"}, "description": "Các đoạn nội dung"},
            "cover": _COVER,
            "description": {"type": "string", "description": "Mô tả ngắn (tuỳ chọn)"},
            "images": {"type": "array", "items": {"type": "string"}, "description": "Link ảnh công khai chèn cuối bài, JPG dưới 1 MB (tuỳ chọn)"},
            "link_url": {"type": "string"}, "link_label": {"type": "string"},
            "author": {"type": "string"}, "hidden": _HIDDEN, "oa": _OA},
            "required": ["title", "paragraphs", "cover"]},
    )
    ctx.register_tool(
        name="zalo_oa_post_video", min_mode="full", check_fn=_check, handler=_video,
        description=("ĐĂNG BÀI VIDEO lên trang Zalo OA - hành động THẬT, công khai (hidden=true để tạo bài ẩn). "
                     "video = file .mp4 trong vault hoặc link http(s); tool tải lên Zalo và chờ Zalo xử lý xong "
                     "(có thể vài phút). cover = ảnh đại diện, link công khai. Trả về id và link bài."),
        schema={"type": "object", "properties": {
            "video": {"type": "string", "description": "Đường dẫn .mp4 trong vault hoặc link http(s)"},
            "title": {"type": "string"}, "description": {"type": "string"},
            "cover": _COVER, "hidden": _HIDDEN, "oa": _OA},
            "required": ["video", "title", "cover"]},
    )
    ctx.register_tool(
        name="zalo_oa_post_remove", min_mode="full", check_fn=_check, handler=_remove,
        description="XOÁ HẲN một bài trên trang Zalo OA - không hoàn tác. Chỉ gọi khi người dùng nói rõ xoá đúng bài đó.",
        schema={"type": "object", "properties": {"id": {"type": "string"}, "oa": _OA}, "required": ["id"]},
    )
