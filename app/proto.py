"""Steam /um/ 网关的 protobuf 编解码（纯标准库，无第三方依赖）。

对应 proto: SteamDatabase/Protobufs -> steam/steammessages_familygroups.steamclient.proto
"""
import base64


# ---------------------------------------------------------------- varint
def encode_varint(n: int) -> bytes:
    if n < 0:
        n &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def decode_varint(buf, i):
    v = 0
    shift = 0
    while True:
        b = buf[i]
        i += 1
        v |= (b & 0x7F) << shift
        shift += 7
        if not (b & 0x80):
            return v, i


# ------------------------------------------------------------- field helpers
def _tag(field: int, wire: int) -> bytes:
    return encode_varint((field << 3) | wire)


def field_varint(field, value) -> bytes:
    return _tag(field, 0) + encode_varint(int(value))


def field_fixed64(field, value) -> bytes:
    return _tag(field, 1) + (int(value) & ((1 << 64) - 1)).to_bytes(8, "little")


def field_bytes(field, data) -> bytes:
    if isinstance(data, str):
        data = data.encode("utf-8")
    return _tag(field, 2) + encode_varint(len(data)) + data


def parse_fields(buf):
    """把 protobuf 字节流解析为 [(field_no, wire_type, value)]。"""
    out = []
    i = 0
    n = len(buf)
    while i < n:
        tag, i = decode_varint(buf, i)
        f = tag >> 3
        w = tag & 7
        if w == 0:
            v, i = decode_varint(buf, i)
            out.append((f, 0, v))
        elif w == 1:
            out.append((f, 1, int.from_bytes(buf[i:i + 8], "little")))
            i += 8
        elif w == 2:
            length, i = decode_varint(buf, i)
            out.append((f, 2, buf[i:i + length]))
            i += length
        elif w == 5:
            out.append((f, 5, int.from_bytes(buf[i:i + 4], "little")))
            i += 4
        else:
            raise ValueError("unsupported wire type %d at %d" % (w, i))
    return out


def _first(fields, num, default=None):
    for f, w, v in fields:
        if f == num:
            return v
    return default


def _all(fields, num):
    return [v for f, w, v in fields if f == num]


# ------------------------------------------------------- request encoders
def encode_get_family_group_for_user(steamid, include_group=True) -> str:
    """CFamilyGroups_GetFamilyGroupForUser_Request:
       1 uint64 steamid (varint), 2 bool include_family_group_response
    """
    b = field_varint(1, int(steamid))
    if include_group:
        b += field_varint(2, 1)
    return base64.b64encode(b).decode()


def encode_get_shared_library_apps(
    family_groupid,
    steamid,
    include_own=True,
    include_excluded=True,
    include_non_games=True,
    language="schinese",
    max_apps=100000,
) -> str:
    """CFamilyGroups_GetSharedLibraryApps_Request:
       1 fixed64 family_groupid, 2 bool include_own, 3 bool include_excluded,
       5 string language, 6 uint32 max_apps, 7 bool include_non_games,
       8 fixed64 steamid
    """
    b = field_fixed64(1, int(family_groupid))
    if include_own:
        b += field_varint(2, 1)
    if include_excluded:
        b += field_varint(3, 1)
    b += field_bytes(5, language)
    b += field_varint(6, int(max_apps))
    if include_non_games:
        b += field_varint(7, 1)
    b += field_fixed64(8, int(steamid))
    return base64.b64encode(b).decode()


# ------------------------------------------------------- response decoders
def _decode_member(buf):
    fs = parse_fields(buf)
    return {
        "steamid": str(_first(fs, 1, 0)),
        "role": _first(fs, 2, 0),
        "time_joined": _first(fs, 3, 0),
        "cooldown_seconds_remaining": _first(fs, 4, 0),
    }


def _decode_family_group(buf):
    fs = parse_fields(buf)
    return {
        "name": (_first(fs, 1, b"") or b"").decode("utf-8", "replace"),
        "members": [_decode_member(v) for v in _all(fs, 2)],
        "free_spots": _first(fs, 4, 0),
        "country": (_first(fs, 5, b"") or b"").decode("utf-8", "replace"),
    }


def decode_get_family_group_for_user(buf):
    """CFamilyGroups_GetFamilyGroupForUser_Response"""
    fs = parse_fields(buf)
    fg = _first(fs, 8)
    return {
        "family_groupid": str(_first(fs, 1, 0)),
        "is_not_member_of_any_group": bool(_first(fs, 2, 0)),
        "latest_time_joined": _first(fs, 3, 0),
        "latest_joined_family_groupid": str(_first(fs, 4, 0)),
        "role": _first(fs, 6, 0),
        "cooldown_seconds_remaining": _first(fs, 7, 0),
        "family_group": _decode_family_group(fg) if fg else None,
    }


def _decode_shared_app(buf):
    fs = parse_fields(buf)
    return {
        "appid": _first(fs, 1, 0),
        "owner_steamids": [str(x) for x in _all(fs, 2)],
        "name": (_first(fs, 6, b"") or b"").decode("utf-8", "replace"),
        "capsule_filename": (_first(fs, 8, b"") or b"").decode("utf-8", "replace"),
        "img_icon_hash": (_first(fs, 9, b"") or b"").decode("utf-8", "replace"),
        "exclude_reason": _first(fs, 10, 0),
        "rt_time_acquired": _first(fs, 11, 0),
        "rt_last_played": _first(fs, 12, 0),
        "rt_playtime": _first(fs, 13, 0),
        # 缺省即 k_EAppTypeGame = 1（proto2 default）
        "app_type": _first(fs, 14, 1),
        "content_descriptors": _all(fs, 15),
    }


def decode_shared_library_apps(buf):
    """CFamilyGroups_GetSharedLibraryApps_Response"""
    fs = parse_fields(buf)
    return {
        "owner_steamid": str(_first(fs, 2, 0)),
        "apps": [_decode_shared_app(v) for v in _all(fs, 1)],
    }


# --------------------------------------------------------- enum 名称（展示用）
EXCLUDE_REASON_TEXT = {
    0: "可共享",
    1: "发行商禁止共享",
    2: "许可排除",
    3: "免费游戏",
    4: "私密许可",
    6: "应用类型不符",
    7: "不可退款DLC",
    8: "未发售",
    9: "父应用被排除",
    10: "发行商排除包",
}

APP_TYPE_TEXT = {
    1: "游戏",
    2: "应用",
    4: "工具",
    8: "试玩",
    16: "已废弃",
    32: "DLC",
    64: "指南",
    128: "驱动",
    256: "配置",
    512: "硬件",
    2048: "视频",
    4096: "插件",
    8192: "音乐专辑",
    16384: "系列",
    32768: "漫画",
    65536: "测试版",
}


def exclude_reason_text(code):
    return EXCLUDE_REASON_TEXT.get(int(code), "其他(%s)" % code)


def app_type_text(code):
    return APP_TYPE_TEXT.get(int(code), "其他(%s)" % code)
