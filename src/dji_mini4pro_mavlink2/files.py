"""The MAVLink File Transfer Protocol, for reading only, and the descriptions that are read with it.

There are no files on a disk behind this: what can be read is made here. Photos stay on the aircraft's card.
"""
from __future__ import annotations

import json
import struct
import zlib

from . import mavlink_common as m

HEAD = struct.Struct("<HBBBBBxI")  # seq, session, opcode, size, the opcode it answers, burst complete, offset
ROOM = 251 - HEAD.size
END, RESET, LIST, OPEN, READ, CRC, BURST = 1, 2, 3, 4, 5, 14, 15
ACK, NAK = 128, 129
BAD_SESSION, EOF, UNKNOWN, PROTECTED, NOT_FOUND = 4, 6, 7, 9, 10
WRITING = {6, 7, 8, 9, 10, 11, 12, 13}
AT_ONCE = 8  # packets in a burst


def crc32(data: bytes) -> int:
    """MAVLink's: begins with 0 and is not inverted at the end."""
    return zlib.crc32(data, 0xFFFFFFFF) ^ 0xFFFFFFFF


def descriptions() -> dict[str, bytes]:
    """Component metadata: what the two parameters are. In the form of mavlink/component_metadata."""
    parameter = json.dumps({"version": 1, "parameters": [
        {"name": "RTH_HEIGHT", "type": "Float", "shortDesc": "Return height", "units": "m", "decimalPlaces": 0, "readOnly": True, "group": "DJI", "category": "Standard",
         "longDesc": "Height above the take-off point at which the aircraft returns home. From near home it returns at its present height. Set it with the app on the phone."},
        {"name": "HEIGHT_LIMIT", "type": "Float", "shortDesc": "Height limit", "units": "m", "decimalPlaces": 0, "readOnly": True, "group": "DJI", "category": "Standard",
         "longDesc": "The aircraft does not climb above this height over the take-off point. Set in DJI's own app."},
    ]}).encode()
    general = json.dumps({"version": 1, "vendorName": "DJI, through dji-mini4pro-mavlink2", "modelName": "Mini 4 Pro", "metadataTypes": [
        {"type": m.COMP_METADATA_TYPE_PARAMETER, "uri": "mftp:///parameter.json", "fileCrc": crc32(parameter)}]}).encode()
    return {"general.json": general, "parameter.json": parameter}


def component_metadata(boot_ms: int, files: dict[str, bytes]):
    return m.MAVLink_component_metadata_message(boot_ms, crc32(files["general.json"]), b"mftp:///general.json")


class Files:
    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self.open: dict[tuple[int, int], tuple[int, bytes]] = {}  # one file for each who asks, under the number it was opened with
        self.last: dict[tuple[int, int], tuple[bytes, list[bytes]]] = {}

    def answer(self, payload: bytes, by: tuple[int, int]) -> list[bytes]:
        """The payloads to send back. A repeated request gets the same answer."""
        request, replies = self.last.get(by, (b"", []))
        if payload == request:
            return replies
        seq, session, opcode, size, _, _, offset = HEAD.unpack_from(payload)
        data = payload[HEAD.size:HEAD.size + min(size, ROOM)]
        got = self._do(opcode, session, data, offset, size, by)
        replies = []
        if isinstance(got, int):
            replies.append(self._pack(seq + 1, session, NAK, bytes([got]), opcode, 0, offset))
        else:
            for i, (at, part) in enumerate(got):
                replies.append(self._pack(seq + 1 + i, session, ACK, part, opcode, opcode == BURST and i == len(got) - 1, at))
        self.last[by] = payload, replies
        return replies

    def _do(self, opcode, session, data, offset, size, by) -> int | list[tuple[int, bytes]]:
        """An error, or the parts with their places."""
        name = data.split(b"\0")[0].decode("ascii", "replace").strip("/")
        if opcode in (0, RESET, END):
            self.open.pop(by, None)
            return [(0, b"")]
        if opcode == LIST:
            if name:
                return NOT_FOUND
            entries = [f"F{k}\t{len(v)}\0".encode() for k, v in self.files.items()][offset:]
            return [(offset, b"".join(entries))] if entries else EOF
        if opcode in (OPEN, CRC):
            if name not in self.files:
                return NOT_FOUND
            if opcode == CRC:
                return [(0, struct.pack("<I", crc32(self.files[name])))]
            self.open[by] = session, self.files[name]
            return [(0, struct.pack("<I", len(self.files[name])))]
        if opcode in (READ, BURST):
            if self.open.get(by, (None,))[0] != session:
                return BAD_SESSION
            f, step = self.open[by][1], min(size, ROOM) or ROOM
            if offset >= len(f):
                return EOF
            return [(at, f[at:at + step]) for at in range(offset, len(f), step)][:AT_ONCE if opcode == BURST else 1]
        return PROTECTED if opcode in WRITING else UNKNOWN

    @staticmethod
    def _pack(seq, session, opcode, data, about, complete, offset) -> bytes:
        return (HEAD.pack(seq & 0xFFFF, session, opcode, len(data), about, complete, offset) + data).ljust(251, b"\0")
