"""turn-private: a relay that hands out a private relayed address is skipped (calls.py)."""
from sessionphone.bridge import calls

PRIV = "a=candidate:1 1 udp 16777215 10.1.40.246 50769 typ relay raddr 192.168.127.2 rport 37693"
PUB = "a=candidate:2 1 udp 16777215 77.68.103.218 50000 typ relay raddr 10.172.81.145 rport 1"
HOST = "a=candidate:3 1 udp 2130706431 172.24.32.135 40000 typ host"


def test_all_private_relays_count_as_private():
    assert calls.relay_private("\n".join([HOST, PRIV, PRIV]))


def test_one_public_relay_is_enough():
    assert not calls.relay_private("\n".join([PRIV, PUB]))


def test_no_relay_at_all_is_not_a_private_relay():
    # nothing to skip: a host-only offer is another problem
    assert not calls.relay_private(HOST)


def test_the_turn_host_drops_port_query_and_credentials():
    assert calls._turn_host("turn:user@178.238.38.165:3478?transport=udp") == "178.238.38.165"


# ---- a discarded first try never ends the call ----
import asyncio
import types

from pyee.asyncio import AsyncIOEventEmitter


class FakePC(AsyncIOEventEmitter):
    def __init__(self, configuration=None):
        super().__init__()
        self.configuration = configuration
        self.connectionState = "new"

    def createDataChannel(self, label, **k):
        return AsyncIOEventEmitter()

    def addTrack(self, track):
        pass

    def getTransceivers(self):
        return []

    async def close(self):
        self.connectionState = "closed"
        self.emit("connectionstatechange")
        await asyncio.sleep(0)


def test_skipping_a_private_relay_does_not_close_the_call(monkeypatch):
    monkeypatch.setattr(calls, "_hooks", calls.Hooks(lambda m: None, None, None))
    monkeypatch.setattr(calls, "_call_id", None)
    monkeypatch.setattr(calls, "RTCPeerConnection", FakePC)
    monkeypatch.setattr(calls, "_PRIVATE_TURN", set())
    s = object.__new__(calls.CallSession)
    s.account = types.SimpleNamespace(ice_servers=lambda: [
        {"urls": "turn:10.9.9.9", "username": "u", "credential": "c"},
        {"urls": "turn:198.51.100.2", "username": "u", "credential": "c"}])
    s.voice, s.tasks = None, []
    ended = []

    async def close(why, by_bot=False):
        ended.append(why)
    s.close = close

    async def go():
        pc = await s._build_pc()
        assert s.turn_first == "10.9.9.9" and s.turn_count == 2
        assert await s._private_relay(pc, PRIV, 0) is True
        await asyncio.sleep(0)
        pc2 = await s._build_pc()
        return pc2
    pc2 = asyncio.run(go())
    assert ended == [], ended                       # the call is still open
    assert s.pc is pc2 and s.turn_first == "198.51.100.2"   # the private one went last


# ---- dtls-passive ----
def test_answer_dtls_passive_rewrites_only_when_asked(monkeypatch):
    sdp = "v=0\r\na=setup:active\r\n"
    monkeypatch.setattr(calls, "ANSWER_DTLS", "")
    assert calls.answer_sdp(sdp) == sdp
    monkeypatch.setattr(calls, "ANSWER_DTLS", "passive")
    assert calls.answer_sdp(sdp) == "v=0\r\na=setup:passive\r\n"


def test_aiortc_honours_a_passive_answer():
    from aiortc import RTCPeerConnection, RTCSessionDescription

    async def go():
        a, b = RTCPeerConnection(), RTCPeerConnection()
        a.createDataChannel("x")
        await a.setLocalDescription(await a.createOffer())
        await b.setRemoteDescription(a.localDescription)
        ans = await b.createAnswer()
        await b.setLocalDescription(RTCSessionDescription(
            sdp=ans.sdp.replace("a=setup:active", "a=setup:passive"), type="answer"))
        sdp = b.localDescription.sdp
        await a.close(); await b.close()
        return sdp
    sdp = asyncio.run(go())
    assert "a=setup:passive" in sdp and "a=setup:active" not in sdp
