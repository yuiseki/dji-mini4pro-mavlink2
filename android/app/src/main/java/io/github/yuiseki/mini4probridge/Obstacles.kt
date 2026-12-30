package io.github.yuiseki.mini4probridge

/**
 * The distances of the aircraft's own vision sensors, as DJI tells them: millimetres, [around] in steps of [interval] degrees.
 * Which direction the first one is, and what stands for "nothing seen", is not written down by DJI. So nothing is changed here.
 */
data class Distances(val interval: Int?, val around: List<Int>?, val up: Int?, val down: Int?) {
    override fun toString() = """{"interval":$interval,"around":${around?.joinToString(",", "[", "]")},"up":$up,"down":$down}"""
}

/** Keeps the last ones for as long as they can be believed. */
class Obstacles(private val clock: () -> Long) {
    private var last: Pair<Long, Distances>? = null

    @Synchronized
    fun heard(interval: Int?, around: List<Int>?, up: Int?, down: Int?) {
        last = clock() to Distances(interval, around?.toList(), up, down)
    }

    /** Null when the aircraft has not said anything for [OLD_MS]. */
    @Synchronized
    fun now(): Distances? = last?.takeIf { clock() - it.first <= OLD_MS }?.second

    private companion object {
        const val OLD_MS = 500L
    }
}
