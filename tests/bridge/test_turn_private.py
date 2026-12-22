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
