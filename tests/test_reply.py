"""回帖请求构造与响应解析测试。"""
from types import SimpleNamespace

import pytest

from src.reply import _pack_proto, _parse_body, _resolve_forum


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


class FakeReplyClient:
    """模拟回帖用到的 aiotieba Client 内部接口。"""

    def __init__(self, fid_response, forum):
        self._fid_response = fid_response
        self._forum = forum
        self.requested = {}
        self.account = SimpleNamespace(
            BDUSS="x" * 192,
            STOKEN="s" * 64,
            client_id="client_id",
            cuid_galaxy2="cuid_galaxy2",
            tbs="tbs",
            zid="zid",
            c3_aid="c3_aid",
            sample_id="sample_id",
            android_id="android_id",
            user=SimpleNamespace(user_name="tester"),
        )
        self._http_core = SimpleNamespace(
            pack_proto_request=self._pack_proto_request,
            net_core=SimpleNamespace(send=self._send),
        )

    def _pack_proto_request(self, url, data):
        self.requested["url"] = url
        self.requested["data"] = data
        return b"request"

    async def _send(self, request):
        from src._protobuf import AddPostResIdl_pb2

        assert request == b"request"
        return AddPostResIdl_pb2.AddPostResIdl().SerializeToString()

    async def get_fid(self, fname):
        return self._fid_response

    async def get_forum(self, fname):
        return self._forum

    async def _Client__init_tbs(self):
        return None

    async def _Client__init_zid(self):
        return None

    async def _Client__init_client_id(self):
        return None

    async def _Client__init_sample_id(self):
        return None


def make_reply_client(fid_error=True):
    pytest.importorskip("aiotieba")
    from aiotieba.exception import IntResponse, TiebaValueError

    if fid_error:
        fid_response = IntResponse(0)
        fid_response.err = TiebaValueError("fid is 0")
    else:
        fid_response = IntResponse(28084408)
    forum = SimpleNamespace(err=None, fid=28084408, fname="芳文社坏女孩")
    return FakeReplyClient(fid_response, forum)


@pytest.mark.asyncio
async def test_resolve_forum_falls_back_to_canonical_name():
    client = make_reply_client(fid_error=True)

    fid, fname = await _resolve_forum(client, "芳文社坏女孩吧")

    assert (fid, fname) == (28084408, "芳文社坏女孩")


@pytest.mark.asyncio
async def test_reply_thread_uses_canonical_forum_name():
    from src.reply import reply_thread

    client = make_reply_client(fid_error=True)

    result = await reply_thread(client, "芳文社坏女孩吧", 456, "打卡")

    assert result.err is None
    from src._protobuf import AddPostReqIdl_pb2

    req = AddPostReqIdl_pb2.AddPostReqIdl()
    req.ParseFromString(client.requested["data"])
    assert req.data.kw == "芳文社坏女孩"
    assert req.data.fid == "28084408"
    assert req.data.tid == "456"
    assert req.data.name_show == "tester"
