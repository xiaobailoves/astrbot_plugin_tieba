"""回复主题帖。

aiotieba 4.8.0 起以“风险过高”为由移除了 ``add_post``，但吧主考核保活
依赖在吧内回帖。这里按 4.6.4 的实现保留一份请求构造逻辑，并适配 4.8
的 Client 内部接口（账号信息以及 tbs/zid/client_id/sample_id 的初始化）。

本文件依赖 aiotieba 的私有接口，升级 aiotieba 时需要重点回归测试。
"""
from __future__ import annotations

import datetime
import time
from typing import Any

CMD = 309731

# 与 aiotieba.const.APP_BASE_HOST 一致。保留一份本地常量，避免单元测试
# 环境（未安装 aiotieba）导入失败。
APP_BASE_HOST = "tiebac.baidu.com"


def _pack_proto(
    account: Any,
    fname: str,
    fid: int,
    tid: int,
    show_name: str,
    content: str,
) -> bytes:
    """按 aiotieba 4.6.4 的 add_post 构造请求体。"""
    from ._protobuf import AddPostReqIdl_pb2

    req_proto = AddPostReqIdl_pb2.AddPostReqIdl()
    req_proto.data.common.BDUSS = account.BDUSS
    req_proto.data.common._client_type = 2
    req_proto.data.common._client_version = "12.35.1.0"
    req_proto.data.common._client_id = account.client_id
    req_proto.data.common._phone_imei = "000000000000000"
    req_proto.data.common._from = "1008621x"
    req_proto.data.common.cuid = account.cuid_galaxy2
    current_ts = time.time()
    current_tsms = int(current_ts * 1000)
    current_dt = datetime.datetime.fromtimestamp(current_ts)
    req_proto.data.common._timestamp = current_tsms
    req_proto.data.common.model = "SM-G988N"
    req_proto.data.common.tbs = account.tbs
    req_proto.data.common.net_type = 1
    req_proto.data.common.pversion = "1.0.3"
    req_proto.data.common._os_version = "9"
    req_proto.data.common.brand = "samsung"
    req_proto.data.common.lego_lib_version = "3.0.0"
    req_proto.data.common.applist = ""
    req_proto.data.common.stoken = account.STOKEN
    req_proto.data.common.z_id = account.zid
    req_proto.data.common.cuid_galaxy2 = account.cuid_galaxy2
    req_proto.data.common.cuid_gid = ""
    req_proto.data.common.c3_aid = account.c3_aid
    req_proto.data.common.sample_id = account.sample_id
    req_proto.data.common.scr_w = 720
    req_proto.data.common.scr_w = 1280
    req_proto.data.common.scr_dip = 1.5
    req_proto.data.common.q_type = 0
    req_proto.data.common.is_teenager = 0
    req_proto.data.common.sdk_ver = "2.34.0"
    req_proto.data.common.framework_ver = "3340042"
    req_proto.data.common.naws_game_ver = "1038000"
    req_proto.data.common.active_timestamp = current_tsms - 86400 * 30
    req_proto.data.common.first_install_time = current_tsms - 86400 * 30
    req_proto.data.common.last_update_time = current_tsms - 86400 * 30
    req_proto.data.common.event_day = f"{current_dt.year}{current_dt.month}{current_dt.day}"
    req_proto.data.common.android_id = account.android_id
    req_proto.data.common.cmode = 1
    req_proto.data.common.start_scheme = ""
    req_proto.data.common.start_type = 1
    req_proto.data.common.idfv = "0"
    req_proto.data.common.extra = ""
    req_proto.data.common.user_agent = "aiotieba/4.6.4"
    req_proto.data.common.personalized_rec_switch = 1
    req_proto.data.common.device_score = "0.4"

    req_proto.data.anonymous = "1"
    req_proto.data.can_no_forum = "0"
    req_proto.data.is_feedback = "0"
    req_proto.data.takephoto_num = "0"
    req_proto.data.entrance_type = "0"
    req_proto.data.vcode_tag = "12"
    req_proto.data.new_vcode = "1"
    req_proto.data.content = content
    req_proto.data.fid = str(fid)
    req_proto.data.v_fid = ""
    req_proto.data.v_fname = ""
    req_proto.data.kw = fname
    req_proto.data.is_barrage = "0"
    req_proto.data.from_fourm_id = str(fid)
    req_proto.data.tid = str(tid)
    req_proto.data.is_ad = "0"
    req_proto.data.post_from = "3"
    req_proto.data.name_show = show_name
    req_proto.data.is_pictxt = "0"
    req_proto.data.show_custom_figure = 0
    req_proto.data.is_show_bless = 0

    return req_proto.SerializeToString()


def _parse_body(body: bytes) -> None:
    """解析回帖响应；验证码等异常会抛出，由 reply_thread 收集到 .err。"""
    from ._protobuf import AddPostResIdl_pb2

    res_proto = AddPostResIdl_pb2.AddPostResIdl()
    res_proto.ParseFromString(body)
    if res_proto.error.errorno:
        from aiotieba.exception import TiebaServerError

        raise TiebaServerError(res_proto.error.errorno, res_proto.error.errmsg)
    # need_vcode 是字符串 "0"/"1"；字段缺失时为空串，不能直接 int()。
    need_vcode = res_proto.data.info.need_vcode
    if need_vcode and need_vcode != "0":
        from aiotieba.exception import TiebaValueError

        raise TiebaValueError("Need verify code")


async def _resolve_forum(client: Any, fname: str) -> tuple[int, str]:
    """获取贴吧的 fid 和服务端规范名。

    用户常把吧名写成“某某吧”，而 ``fnameShareApi``（get_fid）不认这种
    带“吧”后缀的名字，会返回 fid 0；``get_forum`` 则会自动纠正。
    """
    from aiotieba.exception import TiebaValueError

    fid_response = await client.get_fid(fname)
    if fid_response.err is None and int(fid_response):
        return int(fid_response), fname

    forum = await client.get_forum(fname)
    if forum.err is not None:
        raise forum.err
    fid = int(getattr(forum, "fid", 0))
    if not fid:
        raise TiebaValueError(f"无法获取贴吧「{fname}」的 fid")
    return fid, str(getattr(forum, "fname", "") or fname)


async def _reply_thread(client: Any, fname: str, tid: int, content: str) -> None:
    import yarl

    fid, fname = await _resolve_forum(client, fname)

    # 与 4.6.4 中 add_post 的初始化顺序保持一致：
    # tbs/zid/client_id/sample_id 都是回帖请求必需的设备参数。
    await client._Client__init_tbs()
    await client._Client__init_zid()
    await client._Client__init_client_id()
    await client._Client__init_sample_id()

    account = client.account
    user = account.user
    show_name = getattr(user, "show_name", "") or getattr(user, "user_name", "")

    data = _pack_proto(account, fname, fid, tid, show_name, content)
    request = client._http_core.pack_proto_request(
        yarl.URL.build(
            scheme="http",
            host=APP_BASE_HOST,
            path="/c/c/post/add",
            query_string=f"cmd={CMD}",
        ),
        data,
    )
    body = await client._http_core.net_core.send(request)
    _parse_body(body)


async def reply_thread(client: Any, fname: str, tid: int, content: str):
    """回复主题帖，返回与 aiotieba 接口一致的 BoolResponse（异常放在 .err）。"""
    from aiotieba.exception import BoolResponse

    try:
        await _reply_thread(client, fname, tid, content)
    except Exception as exc:
        response = BoolResponse()
        response.err = exc
        return response
    return BoolResponse()
