"""家庭库数据采集：/um/ 网关（Playwright 同源）+ 已捕获 JSON 的读取。"""
import base64
import json

from . import proto

STORE = "https://store.steampowered.com"

_JS_FETCH = r"""
async ({svc, method, b64}) => {
  const r = await fetch('/um/' + svc + '/' + method + '/?input_protobuf_encoded=' + encodeURIComponent(b64),
                        {credentials: 'include'});
  const u8 = new Uint8Array(await r.arrayBuffer());
  let s = '';
  const CH = 0x8000;
  for (let i = 0; i < u8.length; i += CH) s += String.fromCharCode(...u8.subarray(i, i + CH));
  return {status: r.status, contentType: r.headers.get('content-type'),
          finalUrl: r.url, len: u8.length, b64: btoa(s)};
}
"""


class LoginRequired(RuntimeError):
    pass


class FamilyCollectError(RuntimeError):
    pass


# ---------------------------------------------------------------- 已捕获文件
def decode_captured(d):
    """d = steam_family_test.json 的结构 → 解码成 family_group / library。"""
    fg = None
    lib = None
    for c in d.get("calls", []):
        buf = base64.b64decode(c["b64"])
        name = c.get("m") or c.get("method")
        if name == "GetFamilyGroupForUser":
            fg = proto.decode_get_family_group_for_user(buf)
        elif name == "GetSharedLibraryApps":
            lib = proto.decode_shared_library_apps(buf)
    return {
        "steamid": d.get("steamid"),
        "family_group": fg,
        "library": lib,
        "time": d.get("time"),
    }


def load_captured_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return decode_captured(json.load(f))


# ---------------------------------------------------------------- Playwright 同源
def collect_with_playwright(steamid, profile_dir, headless=False,
                            timeout_ms=60000, login_wait=True):
    """用 Playwright 持久 profile 在 store 页面上下文里同源 fetch /um/ 接口。

    - 首次没有登录态时：会打开浏览器让用户登录 Steam（含验证码），登录完在终端回车。
    - 需要 pip install playwright && playwright install chromium
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:  # noqa
        raise FamilyCollectError(
            "未安装 playwright（pip install playwright && playwright install chromium）: %s" % e
        )

    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir), headless=headless,
            viewport={"width": 1280, "height": 900},
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()

            def _logged():
                # steamLoginSecure 是 HttpOnly，document.cookie 看不到，要读 context.cookies()
                try:
                    return any(c.get("name") == "steamLoginSecure" for c in ctx.cookies())
                except Exception:
                    return False

            page.goto(STORE + "/", wait_until="domcontentloaded", timeout=timeout_ms)
            logged = _logged()
            if not logged and login_wait:
                print("[collector] 未检测到 Steam 登录态：请在弹出的浏览器里登录 Steam（含验证码）。")
                page.goto(STORE + "/login/", wait_until="domcontentloaded", timeout=timeout_ms)
                try:
                    input("[collector] 登录完成后，回到这里按回车继续……")
                except EOFError:
                    pass
                page.goto(STORE + "/", wait_until="domcontentloaded", timeout=timeout_ms)
                logged = _logged()
            if not logged:
                raise LoginRequired("Steam 未登录（store cookie 无 steamLoginSecure）")

            r1 = page.evaluate(_JS_FETCH, {
                "svc": "FamilyGroups", "method": "GetFamilyGroupForUser",
                "b64": proto.encode_get_family_group_for_user(steamid),
            })
            if r1.get("status") != 200 or "html" in (r1.get("contentType") or ""):
                raise FamilyCollectError(
                    "GetFamilyGroupForUser 失败: HTTP %s %s final=%s"
                    % (r1.get("status"), r1.get("contentType"), r1.get("finalUrl")))
            fg = proto.decode_get_family_group_for_user(base64.b64decode(r1["b64"]))
            if fg.get("is_not_member_of_any_group") or not fg.get("family_groupid"):
                raise FamilyCollectError("该账号不在任何 Steam 家庭组中")

            r2 = page.evaluate(_JS_FETCH, {
                "svc": "FamilyGroups", "method": "GetSharedLibraryApps",
                "b64": proto.encode_get_shared_library_apps(fg["family_groupid"], steamid),
            })
            if r2.get("status") != 200 or "html" in (r2.get("contentType") or ""):
                raise FamilyCollectError(
                    "GetSharedLibraryApps 失败: HTTP %s %s final=%s"
                    % (r2.get("status"), r2.get("contentType"), r2.get("finalUrl")))
            lib = proto.decode_shared_library_apps(base64.b64decode(r2["b64"]))
            return {"steamid": str(steamid), "family_group": fg, "library": lib}
        finally:
            ctx.close()
