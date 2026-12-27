package io.github.yuiseki.mini4probridge

/** An NV21 picture: a full plane of Y, then interleaved V and U at half size. */
class Nv21(val data: ByteArray, val width: Int, val height: Int) {
    companion object {
        /**
         * Shrinks by keeping every n-th pixel, with n the smallest that gets the width to
         * [maxWidth] or less. Returns null when the buffer is shorter than the picture needs.
         */
        fun shrink(src: ByteArray, offset: Int, length: Int, width: Int, height: Int, maxWidth: Int): Nv21? {
            if (width <= 0 || height <= 0 || maxWidth <= 0) return null
            if (length < width * height * 3 / 2 || offset < 0 || offset + length > src.size) return null
            val step = (width + maxWidth - 1) / maxWidth
            val w = width / step and 1.inv()
            val h = height / step and 1.inv()
            if (w == 0 || h == 0) return null
            val out = ByteArray(w * h * 3 / 2)
            var o = 0
            for (y in 0 until h) {
                var i = offset + y * step * width
                for (x in 0 until w) {
                    out[o++] = src[i]
                    i += step
                }
            }
            val chroma = offset + width * height
            for (y in 0 until h / 2) {
                var i = chroma + y * step * width
                for (x in 0 until w / 2) {
                    out[o++] = src[i]
                    out[o++] = src[i + 1]
                    i += 2 * step
                }
            }
            return Nv21(out, w, h)
        }
    }
}
