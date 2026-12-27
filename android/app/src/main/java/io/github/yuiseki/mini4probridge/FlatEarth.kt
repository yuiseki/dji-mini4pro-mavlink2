package io.github.yuiseki.mini4probridge

import kotlin.math.cos

/**
 * Metres north and east of the first place it is given. The scale of a degree of longitude is
 * fixed there: taking it from each new latitude would make a step north look like a step sideways.
 */
class FlatEarth {
    private var origin: Pair<Double, Double>? = null

    fun metres(latitude: Double, longitude: Double): Pair<Double, Double> {
        val (lat0, lon0) = origin ?: (latitude to longitude).also { origin = it }
        val north = Math.toRadians(latitude - lat0) * EARTH_M
        val east = Math.toRadians(longitude - lon0) * EARTH_M * cos(Math.toRadians(lat0))
        return north to east
    }

    private companion object {
        const val EARTH_M = 6_371_000.0
    }
}
