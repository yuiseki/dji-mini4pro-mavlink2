package io.github.yuiseki.mini4probridge

/** An NV21 picture: a full plane of Y, then interleaved V and U at half size. */
class Nv21(val data: ByteArray, val width: Int, val height: Int) {
    companion object {
        /**
         * Shrinks to [maxWidth] or less, every new pixel the mean of those it stands for: by a whole number,
         * or by 3 to 2 where that is enough. Returns null when the buffer is shorter than the picture needs.
         */
        fun shrink(src: ByteArray, offset: Int, length: Int, width: Int, height: Int, maxWidth: Int): Nv21? {
            if (width <= 0 || height <= 0 || maxWidth <= 0) return null
            if (length < width * height * 3 / 2 || offset < 0 || offset + length > src.size) return null
            if (width > maxWidth && width * 2 <= maxWidth * 3 && width % 12 == 0 && height % 12 == 0) return twoThirds(src, offset, width, height)
            val step = (width + maxWidth - 1) / maxWidth
            val w = width / step and 1.inv()
            val h = height / step and 1.inv()
            if (w == 0 || h == 0) return null
            val out = ByteArray(w * h * 3 / 2)
            if (step == 1 && w == width && h == height) {
                System.arraycopy(src, offset, out, 0, out.size)
                return Nv21(out, w, h)
            }
            if (step == 2) {
                half(src, offset, width, w, h, 1, out, 0)
                half(src, offset + width * height, width, w, h / 2, 2, out, w * h)
                return Nv21(out, w, h)
            }
            val n = step * step
            var o = 0
            for (y in 0 until h) for (x in 0 until w) {
                var sum = n / 2
                var i = offset + y * step * width + x * step
                for (r in 0 until step) {
                    for (c in 0 until step) sum += src[i + c].toInt() and 255
                    i += width
                }
                out[o++] = (sum / n).toByte()
            }
            val chroma = offset + width * height
            for (y in 0 until h / 2) for (x in 0 until w / 2) {
                var v = n / 2
                var u = n / 2
                var i = chroma + y * step * width + 2 * x * step
                for (r in 0 until step) {
                    for (c in 0 until step) {
                        v += src[i + 2 * c].toInt() and 255
                        u += src[i + 2 * c + 1].toInt() and 255
                    }
                    i += width
                }
                out[o++] = (v / n).toByte()
                out[o++] = (u / n).toByte()
            }
            return Nv21(out, w, h)
        }

        /** The general way, written out for 2 x 2: it runs for every picture of the video. [gap] is 2 for the pairs of the colours. */
        private fun half(src: ByteArray, from: Int, width: Int, w: Int, rows: Int, gap: Int, out: ByteArray, to: Int) {
            val a = ByteArray(2 * w)
            val b = ByteArray(2 * w)
            for (y in 0 until rows) {
                System.arraycopy(src, from + 2 * y * width, a, 0, 2 * w)
                System.arraycopy(src, from + (2 * y + 1) * width, b, 0, 2 * w)
                val o = to + y * w
                if (gap == 1) {
                    for (x in 0 until w) {
                        val i = 2 * x
                        out[o + x] = (((a[i].toInt() and 255) + (a[i + 1].toInt() and 255) + (b[i].toInt() and 255) + (b[i + 1].toInt() and 255) + 2) shr 2).toByte()
                    }
                } else {
                    for (x in 0 until w) {
                        val i = 2 * x - (x and 1)
                        out[o + x] = (((a[i].toInt() and 255) + (a[i + 2].toInt() and 255) + (b[i].toInt() and 255) + (b[i + 2].toInt() and 255) + 2) shr 2).toByte()
                    }
                }
            }
        }

        private fun twoThirds(src: ByteArray, offset: Int, width: Int, height: Int): Nv21 {
            val w = width / 3 * 2
            val h = height / 3 * 2
            val out = ByteArray(w * h * 3 / 2)
            // Of three pixels in a row the first new one takes the first and half of the second.
            fun plane(from: Int, to: Int, columns: Int, rows: Int, gap: Int) {
                for (y in 0 until rows) {
                    val near = from + (y / 2 * 3 + (y and 1) * 2) * width
                    val half = from + (y / 2 * 3 + 1) * width
                    var o = to + y * w
                    for (x in 0 until columns) {
                        val a = (x / 2 * 3 + (x and 1) * 2) * gap
                        val b = (x / 2 * 3 + 1) * gap
                        for (k in 0 until gap) {
                            out[o++] = ((4 * (src[near + a + k].toInt() and 255) + 2 * (src[near + b + k].toInt() and 255) +
                                2 * (src[half + a + k].toInt() and 255) + (src[half + b + k].toInt() and 255) + 4) / 9).toByte()
                        }
                    }
                }
            }
            plane(offset, 0, w, h, 1)
            plane(offset + width * height, w * h, w / 2, h / 2, 2)
            return Nv21(out, w, h)
        }
    }
}
