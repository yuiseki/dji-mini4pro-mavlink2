package io.github.yuiseki.mini4probridge

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Bundle
import java.io.IOException

/**
 * The phone's own H.264 encoder, set for little delay: no B-frames, and every key frame carries what a
 * decoder needs to begin with it. [out] gets one coded picture, whether it is a key frame, and the time given to [put].
 */
class H264(private val width: Int, private val height: Int, kbits: Int, fps: Int, private val out: (ByteArray, Boolean, Long) -> Unit) {
    private val codec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)

    @Volatile
    private var running = true
    private val reader = Thread(::read, "link-h264")

    /** How the encoder lays out what it reads: bytes a row, and rows before the colours begin. */
    private val stride: Int
    private val rows: Int

    init {
        val f = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height).apply {
            setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatYUV420SemiPlanar)
            setInteger(MediaFormat.KEY_BIT_RATE, kbits * 1000)
            setInteger(MediaFormat.KEY_BITRATE_MODE, MediaCodecInfo.EncoderCapabilities.BITRATE_MODE_CBR)
            setInteger(MediaFormat.KEY_FRAME_RATE, fps)
            setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2)
            setInteger(MediaFormat.KEY_MAX_B_FRAMES, 0)
            setInteger(MediaFormat.KEY_PREPEND_HEADER_TO_SYNC_FRAMES, 1)
            setInteger(MediaFormat.KEY_LATENCY, 1)
            setInteger(MediaFormat.KEY_PRIORITY, 0)
        }
        try {
            codec.configure(f, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
            codec.start()
            val l = codec.inputFormat
            stride = if (l.containsKey(MediaFormat.KEY_STRIDE)) l.getInteger(MediaFormat.KEY_STRIDE) else width
            rows = if (l.containsKey(MediaFormat.KEY_SLICE_HEIGHT)) l.getInteger(MediaFormat.KEY_SLICE_HEIGHT) else height
        } catch (e: Exception) {
            codec.release()
            throw IOException("no encoder for ${width}x$height at $kbits kbit/s: $e")
        }
        reader.isDaemon = true
        reader.start()
    }

    /** False too when the encoder broke down: then another is made. */
    fun fits(p: Nv21) = running && p.width == width && p.height == height

    /** Leaves the picture out when the encoder is still busy: late is worse than missing. */
    fun put(p: Nv21, time: Long) {
        val i = codec.dequeueInputBuffer(10_000)
        if (i < 0) return
        val to = codec.getInputBuffer(i)!!
        // NV21 has V before U, the encoder wants U first. Whole rows at a time: one put for each byte took 45 ms.
        val row = ByteArray(width)
        for (y in 0 until height) {
            to.position(y * stride)
            to.put(p.data, y * width, width)
        }
        for (y in 0 until height / 2) {
            val from = (height + y) * width
            var x = 0
            while (x < width) {
                row[x] = p.data[from + x + 1]
                row[x + 1] = p.data[from + x]
                x += 2
            }
            to.position((rows + y) * stride)
            to.put(row)
        }
        codec.queueInputBuffer(i, 0, to.position(), time / 1000, 0)
    }

    fun key() = codec.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) })

    private fun read() {
        val info = MediaCodec.BufferInfo()
        try {
            while (running) {
                val i = codec.dequeueOutputBuffer(info, 50_000)
                if (i < 0) continue
                if (info.size > 0 && info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG == 0) {
                    val bytes = ByteArray(info.size)
                    codec.getOutputBuffer(i)!!.apply { position(info.offset) }.get(bytes)
                    out(bytes, info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME != 0, info.presentationTimeUs * 1000)
                }
                codec.releaseOutputBuffer(i, false)
            }
        } catch (e: IllegalStateException) {
            running = false // see [fits]
        }
    }

    fun close() {
        running = false
        reader.join(500)
        try { codec.stop() } catch (_: IllegalStateException) {}
        codec.release()
    }
}
