"""回帖请求构造与响应解析测试（不依赖 aiotieba 本体）。"""
from types import SimpleNamespace

import pytest

from src.reply import _pack_proto, _parse_body


def make_account():
    return SimpleNamespace(
        BDUSS="bduss",
        STOKEN="stoken",
        client_id="client_id",
        cuid_galaxy2="cuid_galaxy2",
        tbs="tbs",
        zid="zid",
        c3_aid="c3_aid",
        sample_id="sample_id",
        android_id="android_id",
    )


def test_pack_proto_contains_required_fields():
    from src._protobuf import AddPostReqIdl_pb2

    data = _pack_proto(make_account(), "吧A", 123, 456, "昵称", "打卡")

    req = AddPostReqIdl_pb2.AddPostReqIdl()
    req.ParseFromString(data)
    assert req.data.common.BDUSS == "bduss"
    assert req.data.common.stoken == "stoken"
    assert req.data.common.tbs == "tbs"
    assert req.data.common.z_id == "zid"
    assert req.data.common._client_id == "client_id"
    assert req.data.common.sample_id == "sample_id"
    assert req.data.kw == "吧A"
    assert req.data.fid == "123"
    assert req.data.tid == "456"
    assert req.data.name_show == "昵称"
    assert req.data.content == "打卡"


def test_parse_body_success():
    from src._protobuf import AddPostResIdl_pb2

    res = AddPostResIdl_pb2.AddPostResIdl()
    _parse_body(res.SerializeToString())


def test_parse_body_need_vcode():
    pytest.importorskip("aiotieba")
    from aiotieba.exception import TiebaValueError

    from src._protobuf import AddPostResIdl_pb2

    res = AddPostResIdl_pb2.AddPostResIdl()
    res.data.info.need_vcode = "1"

    with pytest.raises(TiebaValueError):
        _parse_body(res.SerializeToString())


def test_parse_body_server_error():
    pytest.importorskip("aiotieba")
    from aiotieba.exception import TiebaServerError

    from src._protobuf import AddPostResIdl_pb2

    res = AddPostResIdl_pb2.AddPostResIdl()
    res.error.errorno = 340006
    res.error.errmsg = "验证码错误"

    with pytest.raises(TiebaServerError) as exc_info:
        _parse_body(res.SerializeToString())

    assert exc_info.value.code == 340006
