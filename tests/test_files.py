"""File transfer with pymavlink's own client, and by hand where it is too polite."""
import json
import struct

import pytest
from pymavlink import mavftp
from pymavlink.dialects.v20 import common as c

from test_gcs import Rig
from dji_mini4pro_mavlink2 import files
from dji_mini4pro_mavlink2.files import HEAD, Files


@pytest.fixture
def rig():
    r = Rig()
    yield r
    r.station.close()
    r.gcs.close()


def test_pymavlinks_client_reads_the_files(rig, tmp_path):
    ftp = mavftp.MAVFTP(rig.gcs, 1, 1)
    for name in ("general.json", "parameter.json"):
        ftp.cmd_get([f"/{name}", str(tmp_path / name)])
        ftp.process_ftp_reply("OpenFileRO", timeout=10)
        got = (tmp_path / name).read_bytes()
        assert got == files.descriptions()[name]
    listed = json.loads((tmp_path / "general.json").read_bytes())["metadataTypes"][0]
    assert listed["fileCrc"] == files.crc32((tmp_path / "parameter.json").read_bytes())


def test_every_parameter_is_described_and_said_to_be_read_only(rig):
    rig.gcs.mav.param_request_list_send(1, 1)
    sent = {rig.get("PARAM_VALUE").param_id for _ in range(2)}
    known = json.loads(files.descriptions()["parameter.json"])["parameters"]
    assert {p["name"] for p in known} == sent and all(p["readOnly"] for p in known)


def test_the_way_to_the_first_file_is_told(rig):
    assert rig.command(c.MAV_CMD_REQUEST_MESSAGE, 397) == c.MAV_RESULT_ACCEPTED
    x = files.component_metadata(5, files.descriptions())
    assert x.uri == "mftp:///general.json" and x.file_crc == files.crc32(files.descriptions()["general.json"])


def ask(f, opcode, data=b"", offset=0, size=None, seq=1, by=(255, 190)):
    out = f.answer((HEAD.pack(seq, 0, opcode, len(data) if size is None else size, 0, 0, offset) + data).ljust(251, b"\0"), by)
    return [(*HEAD.unpack_from(p), p[HEAD.size:HEAD.size + p[4]]) for p in out]


def test_bursts_go_on_where_they_ended():
    f, whole, got, seq = Files({"a": bytes(range(256)) * 20}), bytes(range(256)) * 20, b"", 3
    assert struct.unpack("<I", ask(f, files.OPEN, b"/a", seq=1)[0][-1]) == (5120,)
    while True:
        r = ask(f, files.BURST, offset=len(got), size=239, seq=seq)
        if r[0][2] == files.NAK:
            assert r[0][-1] == bytes([files.EOF])
            break
        assert [x[0] for x in r] == list(range(seq + 1, seq + 1 + len(r)))
        assert [x[5] for x in r] == [0] * (len(r) - 1) + [1]
        for x in r:
            assert x[6] == len(got)
            got += x[-1]
        seq = r[-1][0] + 1
    assert got == whole


@pytest.mark.parametrize("opcode", sorted(files.WRITING))
def test_nothing_can_be_written(opcode):
    f = Files({"a": b"1"})
    assert ask(f, opcode, b"/a")[0][-1] == bytes([files.PROTECTED]) and f.files == {"a": b"1"}


@pytest.mark.parametrize("name", [b"/b", b"/../etc/passwd", b"//etc/passwd", b"\xff\xfe"])
def test_what_is_not_there_is_not_there(name):
    assert ask(Files({"a": b"1"}), files.OPEN, name)[0][-1] == bytes([files.NOT_FOUND])


def test_a_lost_answer_is_given_again_and_two_readers_do_not_mix():
    f = Files({"a": b"A" * 300, "b": b"B" * 300})
    one, two = (255, 190), (254, 190)
    ask(f, files.OPEN, b"/a", by=one)
    ask(f, files.OPEN, b"/b", by=two)
    first = ask(f, files.READ, size=239, seq=5, by=one)
    assert first == ask(f, files.READ, size=239, seq=5, by=one) and first[0][-1] == b"A" * 239
    assert ask(f, files.READ, size=239, seq=5, by=two)[0][-1] == b"B" * 239
    ask(f, files.END, seq=7, by=one)
    assert ask(f, files.READ, size=239, seq=9, by=one)[0][-1] == bytes([files.BAD_SESSION])


def test_the_number_of_the_session_comes_back():
    """MAVProxy chooses one by itself and drops answers with another."""
    f, by = Files({"a": b"xyz"}), (255, 230)

    def one(opcode, session, seq, data=b""):
        out = f.answer((HEAD.pack(seq, session, opcode, len(data) or 239, 0, 0, 0) + data).ljust(251, b"\0"), by)
        return HEAD.unpack_from(out[0])[1:3], out[0][HEAD.size:HEAD.size + out[0][4]]

    assert one(files.LIST, 209, 1, b"/")[0] == (209, files.ACK)
    assert one(files.OPEN, 209, 3, b"/a")[0] == (209, files.ACK)
    assert one(files.READ, 209, 5) == ((209, files.ACK), b"xyz")
    assert one(files.READ, 7, 7) == ((7, files.NAK), bytes([files.BAD_SESSION]))


def test_the_list_ends():
    f = Files({"a": b"1", "b": b"22"})
    assert ask(f, files.LIST, b"/")[0][-1] == b"Fa\t1\0Fb\t2\0"
    assert ask(f, files.LIST, b"/", offset=2, seq=2)[0][-1] == bytes([files.EOF])
