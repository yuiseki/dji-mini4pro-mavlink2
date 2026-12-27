"""The header of a message from the phone (see LinkServer.kt), and the phone's clock."""
import struct

HEADER = struct.Struct(">IcQ")


class Clock:
    """Offset between the phone's clock and time.time_ns(), from the quickest recent ping."""

    def __init__(self, keep=30):
        self.keep, self.samples = keep, []

    def add(self, sent_ns, phone_ns, received_ns):
        self.samples.append((received_ns - sent_ns, (sent_ns + received_ns) // 2 - phone_ns))
        self.samples = self.samples[-self.keep:]

    @property
    def rtt_ms(self):
        return min(self.samples)[0] / 1e6 if self.samples else None

    def to_local_ns(self, phone_ns):
        return phone_ns + min(self.samples)[1] if self.samples else None
