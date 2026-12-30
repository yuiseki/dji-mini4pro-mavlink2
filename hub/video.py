"""The H.264 video of the phone, turned into single JPEGs for everything that wants pictures. Needs PyAV and Pillow.

Not OpenCV: on a Mac both bring their own FFmpeg, and the system warns of crashes when one program loads the two.
"""
import io

import av


class Film:
    def __init__(self, quality=88):
        self.quality, self.codec = quality, None

    def jpegs(self, body):
        """body is that of a message F: one byte, 1 for a key frame, then the coded picture. Raises ValueError when it is broken."""
        if body[:1] == b"\x01":
            # Begins afresh with every key frame, so that nothing broken lasts longer than that.
            self.codec = av.CodecContext.create("h264", "r")
            self.codec.thread_count = 1  # more would hold pictures back
            self.codec.flags |= av.codec.context.Flags.low_delay
        if not self.codec:
            return []
        try:
            pictures = self.codec.decode(av.Packet(body[1:]))
        except av.FFmpegError as e:
            self.codec = None
            raise ValueError(f"video: {e}")
        return [self._jpeg(p) for p in pictures]

    def _jpeg(self, picture):
        out = io.BytesIO()
        picture.to_image().save(out, "JPEG", quality=self.quality)
        return out.getvalue()
