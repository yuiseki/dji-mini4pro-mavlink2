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
        assertEquals("MacBook が操縦中", Monitor.of(up.copy(stickMode = true), real.copy(engaged = true)).who)
        assertEquals("あなた (RC) が操縦中", Monitor.of(up, real).who)
        assertEquals("自動で着陸中", Monitor.of(up.copy(mode = "Landing"), real).who)
        assertEquals("着陸が止まって待っています", Monitor.of(up.copy(mode = "Landing", landingWaits = true), real).who)
        assertEquals("飛行計画を実行中", Monitor.of(up.copy(mode = "F-WP"), real).who)
        assertEquals("自動で帰還中 (RTH)", Monitor.of(up.copy(mode = "GoHome"), real).who)
        assertEquals("地上で待機", Monitor.of(up.copy(flying = false, motors = false), real).who)
        assertEquals("プロペラ回転中", Monitor.of(up.copy(flying = false), real).who)
    }

    @Test
    fun aLostAircraftIsNotShownAsIfItWereThere() {
        val s = Monitor.of(up.copy(aircraft = false), real.copy(engaged = true))
        assertEquals("機体とつながっていません", s.who)
        assertEquals(Tone.BAD, s.tone)
        assertEquals("-", s.altitude)
        assertTrue(s.cells.filter { it.name in setOf("機体の電池", "GPS") }.all { it.value == "-" })
        assertEquals("90", s.cells.first { it.name == "RC の電池" }.value)
    }

    @Test
    fun sticksLeftWithADeadProgramAreAlarming() {
        val s = Monitor.of(up.copy(stickMode = true), LinkStatus())
        assertEquals("操縦権がアプリに残っています", s.who)
        assertEquals(Tone.BAD, s.tone)
        assertTrue("一時停止" in s.detail)
    }

    @Test
    fun tellsHowToLandAfterTakingOver() {
        assertTrue("左スティック" in Monitor.of(up, real.copy(latched = true)).detail)
    }

    @Test
    fun numbersAreRounded() {
        val s = Monitor.of(up, real)
        assertEquals(listOf("2.9", "0.3", "1.3"), listOf(s.altitude, s.speed, s.distance))
    }

    @Test
    fun theMostUrgentWarningComesFirst() {
        assertTrue(Monitor.of(up, real).warnings.isEmpty())
        val w = Monitor.of(up.copy(remoteBattery = 20, wind = 9.0, homeHeight = 100, satellites = 6), real).warnings
        assertTrue("RC の電池" in w[0])
        assertEquals(3, w.size)
    }

    @Test
    fun theReturnHeightMattersOnTheGroundOnly() {
        val high = up.copy(homeHeight = 100)
        assertTrue(Monitor.of(high, real).warnings.isEmpty())
        assertTrue(Monitor.of(high.copy(flying = false, motors = false), real).warnings.any { "RTH" in it })
    }

    @Test
    fun saysWhatTheMacMayDo() {
        fun mac(s: LinkStatus) = Monitor.of(up, s).cells.first { it.name == "MacBook" }.value
        assertEquals("停止中", mac(LinkStatus()))
        assertEquals("接続待ち", mac(LinkStatus(running = true)))
        assertEquals("受信のみ", mac(LinkStatus(running = true, client = true)))
        assertEquals("操縦可", mac(LinkStatus(running = true, client = true, fly = true, real = true)))
        assertEquals("ロック中", mac(LinkStatus(running = true, client = true, fly = true, real = true, latched = true)))
        assertEquals("模擬のみ", mac(LinkStatus(running = true, client = true, fly = true)))
    }

    @Test
    fun buttonsThatWouldCutTheLinkAreOffWhileTheMacFlies() {
        assertFalse(Monitor.of(up, real.copy(engaged = true)).mayRestart)
        assertFalse(Monitor.of(up, real).mayRestart)
        assertTrue(Monitor.of(up.copy(flying = false, motors = false), real).mayRestart)
    }

    @Test
    fun unknownStaysUnknown() {
        val s = Monitor.of(Reading(aircraft = true), LinkStatus())
        assertEquals("-", s.altitude)
        assertTrue(s.cells.first { it.name == "RC の電池" }.value == "-")
        assertTrue(s.warnings.isEmpty())
    }
}
