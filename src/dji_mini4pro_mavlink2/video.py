"""The phone's H.264 as it is, in RTP packets for the ground station (RFC 6184). Nothing is decoded or coded again."""
from __future__ import annotations

import os
import queue
import re
import socket
import struct
import threading
import time

MAX = 1200  # bytes in a packet, so that none is cut on its way
TYPE = 96  # what QGroundControl expects of H.264
# Between two pictures. The network brings several at once now and then, and QGroundControl 5.1.5 keeps only two coded
# pictures before its decoder: it throws the older ones away, and what builds on them comes out wrong.
GAP_S = 0.015


class Rtp:
    def __init__(self, to: tuple[str, int]):
        self.to, self.sock = to, socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.seq, self.source, self.waiting = 0, os.urandom(4), queue.SimpleQueue()
        threading.Thread(target=self._run, daemon=True).start()

    def picture(self, coded: bytes, ns: int):
        """coded: one picture as Annex B, a key frame with its parameter sets before it. Returns at once."""
        self.waiting.put((coded, ns))

    def _run(self):
        while True:
            coded, ns = self.waiting.get()
            self._send(coded, ns)
            time.sleep(GAP_S)

    def _send(self, coded: bytes, ns: int):
        parts = [p for unit in re.split(rb"\x00\x00\x00?\x01", coded) if unit for p in self._parts(unit)]
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            head = struct.pack(">BBHI", 0x80, last << 7 | TYPE, self.seq, ns * 9 // 100_000 & 0xFFFFFFFF)  # a clock of 90 kHz
            self.seq = self.seq + 1 & 0xFFFF
            try:
                self.sock.sendto(head + self.source + part, self.to)
            except OSError:
                pass  # nobody is listening yet

    @staticmethod
    def _parts(unit: bytes):
        if len(unit) <= MAX:
            return [unit]
        head, body, step = unit[0], unit[1:], MAX - 2
        cuts = range(0, len(body), step)
        return [bytes([head & 0xE0 | 28, (i == 0) << 7 | (i + step >= len(body)) << 6 | head & 31]) + body[i:i + step] for i in cuts]
