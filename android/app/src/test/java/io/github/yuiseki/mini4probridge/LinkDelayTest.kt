package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class LinkDelayTest {
    private val ms = 1_000_000L
    private val d = LinkDelay()

    /** The two clocks have nothing in common. */
    private fun ping(sentMs: Long, delayMs: Long) = d.ping(9_000_000_000_000L + sentMs * ms, (sentMs + delayMs) * ms)

    @Test
    fun nothingIsKnownBeforeTheFirstPing() = assertNull(d.ms(5 * ms))

    @Test
    fun countsFromTheQuickestPing() {
        ping(0, 5); ping(500, 45)
        assertEquals(40, d.ms(550 * ms))
    }

    @Test
    fun aPeakStaysForThreeSeconds() {
        ping(0, 5); ping(500, 305)
        for (i in 2..6) ping(i * 500L, 5)
        assertEquals(300, d.ms(3010 * ms))
        for (i in 7..9) ping(i * 500L, 5)
        assertEquals(0, d.ms(4510 * ms))
    }

    @Test
    fun silenceCounts() {
        ping(0, 5); ping(500, 5)
        assertEquals(0, d.ms(900 * ms))
        assertEquals(3500, d.ms(4505 * ms))
    }

    @Test
    fun forgetsAnOldBest() {
        ping(0, 5)
        for (i in 1..130) ping(i * 500L, 25)
        assertEquals(0, d.ms(65_030 * ms))
    }

    @Test
    fun aNewComputerBeginsAnew() {
        ping(0, 5)
        d.reset()
        assertNull(d.ms(10 * ms))
    }
}
