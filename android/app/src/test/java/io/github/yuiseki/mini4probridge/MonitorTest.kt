package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MonitorTest {
    private val up = Reading(
        aircraft = true, flying = true, motors = true, mode = "P-GPS", altitude = 2.94, speed = 0.31, distance = 1.26, battery = 80,
        batteryTemperature = 31.0, remoteBattery = 90, phoneBattery = 100, satellites = 21, signal = 100, wind = 1.0, homeHeight = 60, homeKnown = true,
    )
    private val real = LinkStatus(client = true, fly = true, real = true)

    @Test
    fun saysWhoFlies() {
        assertEquals("COMPUTER is flying", Monitor.of(up.copy(stickMode = true), real.copy(engaged = true)).who)
        assertEquals("YOU are flying", Monitor.of(up, real).who)
        assertEquals("Landing by itself", Monitor.of(up.copy(mode = "Landing"), real).who)
        assertEquals("Landing waits for you", Monitor.of(up.copy(mode = "Landing", landingWaits = true), real).who)
        assertEquals("Flying a mission", Monitor.of(up.copy(mode = "F-WP"), real).who)
        assertEquals("Returning home by itself", Monitor.of(up.copy(mode = "GoHome"), real).who)
        assertEquals("On the ground", Monitor.of(up.copy(flying = false, motors = false), real).who)
        assertEquals("Propellers turning", Monitor.of(up.copy(flying = false), real).who)
    }

    @Test
    fun aLostAircraftIsNotShownAsIfItWereThere() {
        val s = Monitor.of(up.copy(aircraft = false), real.copy(engaged = true))
        assertEquals("No aircraft", s.who)
        assertEquals(Tone.BAD, s.tone)
        assertEquals("-", s.altitude)
        assertEquals("-", s.battery[0].value)
        assertTrue(s.signal.all { it.value == "-" })
        assertEquals("90", cell(s.battery, "REMOTE").value)
    }

    @Test
    fun sticksLeftWithADeadProgramAreAlarming() {
        val s = Monitor.of(up.copy(stickMode = true), LinkStatus())
        assertEquals("The app still holds the sticks", s.who)
        assertEquals(Tone.BAD, s.tone)
        assertTrue("pause" in s.detail)
    }

    @Test
    fun tellsHowToLandAfterTakingOver() {
        assertTrue("left stick" in Monitor.of(up, real.copy(latched = true)).detail)
    }

    @Test
    fun numbersAreRounded() {
        val s = Monitor.of(up, real)
        assertEquals(listOf("2.9", "0.3", "1.3"), listOf(s.altitude, s.rest[0].value, s.rest[1].value))
    }

    @Test
    fun theMostUrgentWarningComesFirst() {
        assertTrue(Monitor.of(up, real).warnings.isEmpty())
        val w = Monitor.of(up.copy(remoteBattery = 20, wind = 9.0, homeHeight = 100, satellites = 6), real).warnings
        assertTrue("Remote battery" in w[0])
        assertEquals(3, w.size)
    }

    @Test
    fun theReturnHeightMattersOnTheGroundOnly() {
        val high = up.copy(homeHeight = 100)
        assertTrue(Monitor.of(high, real).warnings.isEmpty())
        assertTrue(Monitor.of(high.copy(flying = false, motors = false), real).warnings.any { "Return height" in it })
    }

    @Test
    fun saysWhatTheMacMayDo() {
        fun mac(s: LinkStatus) = cell(Monitor.of(up, s).rest, "COMPUTER").value
        assertEquals("OFF", mac(LinkStatus()))
        assertEquals("WAITING", mac(LinkStatus(running = true)))
        assertEquals("VIEW ONLY", mac(LinkStatus(running = true, client = true)))
        assertEquals("MAY FLY", mac(LinkStatus(running = true, client = true, fly = true, real = true)))
        assertEquals("LOCKED", mac(LinkStatus(running = true, client = true, fly = true, real = true, latched = true)))
        assertEquals("SIM ONLY", mac(LinkStatus(running = true, client = true, fly = true)))
    }

    @Test
    fun buttonsThatWouldCutTheLinkAreOffWhileTheMacFlies() {
        assertFalse(Monitor.of(up, real.copy(engaged = true)).mayRestart)
        assertFalse(Monitor.of(up, real).mayRestart)
        assertTrue(Monitor.of(up.copy(flying = false, motors = false), real).mayRestart)
    }

    private fun cell(of: List<Cell>, name: String) = of.first { it.name == name }

    @Test
    fun theLinkToTheComputerIsShown() {
        fun of(delay: Int?, client: Boolean = true) = Monitor.of(up, real.copy(client = client, delayMs = delay))
        assertEquals(Cell("COMPUTER", "40", "ms"), cell(of(40).signal, "COMPUTER"))
        assertEquals(Tone.WARN, cell(of(200).signal, "COMPUTER").tone)
        assertEquals(Tone.BAD, cell(of(400).signal, "COMPUTER").tone)
        assertEquals("-", cell(of(null).signal, "COMPUTER").value)
        assertEquals("-", cell(of(40, client = false).signal, "COMPUTER").value)
        val gone = of(4200)
        assertEquals(Cell("COMPUTER", "4", "s", Tone.BAD), cell(gone.signal, "COMPUTER"))
        assertTrue("remote still works" in gone.warnings[0])
    }

    @Test
    fun aWeakWifiIsToldBeforeItBreaks() {
        assertEquals(Tone.PLAIN, cell(Monitor.of(up.copy(wifi = -52), real).signal, "WI-FI").tone)
        assertEquals(Tone.WARN, cell(Monitor.of(up.copy(wifi = -64), real).signal, "WI-FI").tone)
        assertEquals(Tone.BAD, cell(Monitor.of(up.copy(wifi = -73), real).signal, "WI-FI").tone)
        assertEquals("-", cell(Monitor.of(up, real).signal, "WI-FI").value)
    }

    @Test
    fun heatIsShownAndTheAircraftsOwnWarningComesFirst() {
        assertEquals(Cell("AIRCRAFT TEMP", "31.0", "°C"), cell(Monitor.of(up.copy(batteryTemperature = 31.0), real).battery, "AIRCRAFT TEMP"))
        assertEquals(Tone.WARN, cell(Monitor.of(up.copy(batteryTemperature = 51.0), real).battery, "AIRCRAFT TEMP").tone)
        assertTrue("TOO HOT" in Monitor.of(up.copy(tooHot = true, remoteBattery = 20), real).warnings[0])
    }

    @Test
    fun unknownStaysUnknown() {
        val s = Monitor.of(Reading(aircraft = true), LinkStatus())
        assertEquals("-", s.altitude)
        assertTrue(cell(s.battery, "REMOTE").value == "-")
        assertTrue(s.warnings.isEmpty())
    }
}
