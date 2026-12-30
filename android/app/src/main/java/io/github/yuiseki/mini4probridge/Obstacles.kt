package io.github.yuiseki.mini4probridge

/**
 * The distances of the aircraft's own vision sensors, as DJI tells them: millimetres, [around] in steps of [interval] degrees.
 * Which direction the first one is, is not written down by DJI. So nothing is changed here.
 *
 * 60000 IS NOT "FREE". A Mini 4 Pro on the floor, with a person 1 m away, says 60000 for all 360 directions and for the floor below it
 * (measured 2026-12-31), while [avoidance] says that no sensor is at work. Believe a direction only while its "sees..." is true.
 */
data class Distances(val interval: Int?, val around: List<Int>?, val up: Int?, val down: Int?, val age: Long = 0) {
    override fun toString() = """{"interval":$interval,"around":${around?.joinToString(",", "[", "]")},"up":$up,"down":$down,"age":$age}"""
}

/** Keeps the last ones, and says how old they are: DJI tells them only when they change, so an old one can still be true. Whoever steers must decide. */
class Obstacles(private val clock: () -> Long) {
    private var last: Pair<Long, Distances>? = null

    @Synchronized
    fun heard(interval: Int?, around: List<Int>?, up: Int?, down: Int?) {
        last = clock() to Distances(interval, around?.toList(), up, down)
    }

    /** The aircraft is gone, and what it saw with it. */
    @Synchronized
    fun forget() {
        last = null
    }

    @Synchronized
    fun now(): Distances? = last?.let { (at, d) -> d.copy(age = clock() - at) }
}

/**
 * What the aircraft says of its own avoidance, as JSON; null when nothing is on and nothing works. The SDK says the same when there is
 * no aircraft, and its order of events does not tell the two apart, so that is "not known", never "off".
 */
fun avoidance(said: Map<String, Any?>): String? = if (said.values.any { it == true }) LinkJson.of(said) else null
