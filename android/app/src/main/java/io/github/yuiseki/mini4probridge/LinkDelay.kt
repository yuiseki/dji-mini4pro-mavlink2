package io.github.yuiseki.mini4probridge

/**
 * How late the computer's pings are, compared with the quickest of the last minute. The two clocks need not agree, so
 * this is not the whole time a message takes, but what the network adds at its worst: 0 is as good as it gets here.
 */
class LinkDelay {
    private class Ping(val at: Long, val offset: Long)

    private val pings = ArrayDeque<Ping>()

    @Synchronized
    fun reset() = pings.clear()

    /** [sent] is by the computer's clock, [now] by the phone's, both in ns. */
    @Synchronized
    fun ping(sent: Long, now: Long) {
        pings += Ping(now, now - sent)
        while (now - pings.first().at > MINUTE) pings.removeFirst()
    }

    /** The worst of the last 3 s, silence included. Null before the first ping. */
    @Synchronized
    fun ms(now: Long): Int? {
        val last = pings.lastOrNull() ?: return null
        val best = pings.minOf { it.offset }
        val late = pings.filter { now - it.at <= RECENT }.maxOfOrNull { it.offset - best } ?: 0
        return (maxOf(late, now - last.at - EVERY) / 1_000_000).toInt()
    }

    private companion object {
        const val EVERY = 500_000_000L // the hub's pings
        const val RECENT = 3_000_000_000L
        const val MINUTE = 60_000_000_000L
    }
}
