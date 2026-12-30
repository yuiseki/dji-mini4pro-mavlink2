package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PilotTest {
    private class FakeAircraft : Aircraft {
        val calls = mutableListOf<String>()
        val sent = mutableListOf<Velocity>()
        var acceptStick = true
        override fun takeOff(done: (String?) -> Unit) { calls += "takeoff"; done(null) }
        override fun land(done: (String?) -> Unit) { calls += "land"; done(null) }
        override fun goHome(done: (String?) -> Unit) { calls += "home"; done(null) }
        override fun cancelAutoFlight(done: (String?) -> Unit) { calls += "cancel"; done(null) }
        override fun photo(done: (String?) -> Unit) { calls += "photo"; done(null) }
        override fun record(on: Boolean, done: (String?) -> Unit) { calls += "record $on"; done(null) }
        override fun cameraMode(video: Boolean, done: (String?) -> Unit) { calls += "video $video"; done(null) }
        override fun gimbalPitch(degrees: Double, done: (String?) -> Unit) { calls += "gimbal $degrees"; done(null) }
        override fun enableStick(done: (String?) -> Unit) { calls += "enable"; done(if (acceptStick) null else "refused") }
        override fun disableStick() { calls += "disable" }
        override fun send(v: Velocity) { sent += v }
    }

    private var now = 0L
    private val air = FakeAircraft()
    private val events = mutableListOf<String>()
    private val limits = Limits(horizontal = 1.0, vertical = 0.5, yawRate = 30.0, floor = 1.0, ceiling = 5.0, radius = 10.0)
    private var blocked: String? = null
    private val pilot = Pilot(air, limits, { now }, { blocked }) { events += it }
    private val replies = mutableListOf<String?>()

    private fun flying(altitude: Double = 2.0) = pilot.state(airborne = true, altitude = altitude, north = 0.0, east = 0.0, heading = 0.0)
    private fun engage() { flying(); pilot.engage { replies += it } }
    private fun pass(ms: Long) { repeat((ms / 50).toInt()) { now += 50; pilot.tick() } }

    @Test
    fun velocityIsRefusedUntilEngaged() {
        flying()
        assertFalse(pilot.velocity(Velocity(1.0, 0.0, 0.0, 0.0)))
        pass(200)
        assertTrue(air.sent.isEmpty())
    }

    @Test
    fun engageNeedsAnAirborneAircraft() {
        pilot.state(false, 0.0, 0.0, 0.0, 0.0)
        pilot.engage { replies += it }
        assertEquals(listOf<String?>("not flying"), replies)
        assertTrue(air.calls.isEmpty())
    }

    @Test
    fun velocityIsClampedAndRepeated() {
        engage()
        assertTrue(pilot.velocity(Velocity(9.0, -9.0, 9.0, -90.0)))
        pass(150)
        val v = air.sent.last()
        assertEquals(1.0, Math.hypot(v.forward, v.right), 1e-9)
        assertEquals(v.forward, -v.right, 1e-9)
        assertEquals(0.5, v.up, 0.0)
        assertEquals(-30.0, v.yawRate, 0.0)
        assertEquals(3, air.sent.size)
    }

    @Test
    fun notANumberIsRefused() {
        engage()
        assertFalse(pilot.velocity(Velocity(Double.NaN, 0.0, 0.0, 0.0)))
    }

    @Test
    fun silenceStopsTheAircraftThenGivesTheSticksBack() {
        engage()
        pilot.velocity(Velocity(1.0, 0.0, 0.0, 0.0))
        pass(300)
        assertEquals(1.0, air.sent.last().forward, 0.0)
        pass(200)
        assertEquals(Velocity.ZERO, air.sent.last())
        assertFalse("disable" in air.calls)
        pass(3000)
        assertEquals("disable", air.calls.last())
        val n = air.sent.size
        pass(500)
        assertEquals(n, air.sent.size)
        assertFalse(pilot.velocity(Velocity.ZERO))
    }

    @Test
    fun aStickOnTheRemoteTakesOverAndItStaysThatWay() {
        engage()
        pilot.remoteStick(30)
        assertTrue(pilot.engaged)
        pilot.remoteStick(150)
        assertFalse(pilot.engaged)
        assertEquals("disable", air.calls.last())
        assertFalse(pilot.velocity(Velocity(1.0, 0.0, 0.0, 0.0)))
        pilot.engage { replies += it }
        assertEquals("the remote has control, unlock on the phone", replies.last())
        assertFalse(pilot.engaged)
        pilot.unlock()
        pilot.remoteStick(0)
        pilot.engage { replies += it }
        assertTrue(pilot.engaged)
    }

    @Test
    fun losingAuthorityLatchesToo() {
        engage()
        pilot.authorityLost("RC_SWITCH")
        assertFalse(pilot.engaged)
        pilot.engage { replies += it }
        assertFalse(pilot.engaged)
        listOf<(((String?) -> Unit)) -> Unit>({ pilot.takeOff(it) }, { pilot.photo(it) }).forEach { it { r -> replies += r } }
        assertEquals("the remote has control, unlock on the phone", replies[replies.size - 2])
        assertFalse("takeoff" in air.calls)
    }

    @Test
    fun ceilingAndFloorOnlyBlockTheWayOut() {
        engage()
        flying(5.1)
        pilot.velocity(Velocity(0.0, 0.0, 0.5, 0.0)); pass(50)
        assertEquals(0.0, air.sent.last().up, 0.0)
        pilot.velocity(Velocity(0.0, 0.0, -0.5, 0.0)); pass(50)
        assertEquals(-0.5, air.sent.last().up, 0.0)
        flying(0.9)
        pilot.velocity(Velocity(0.0, 0.0, -0.5, 0.0)); pass(50)
        assertEquals(0.0, air.sent.last().up, 0.0)
    }

    @Test
    fun outsideTheRadiusOnlyTheWayBackIsOpen() {
        engage()
        // 11 m north of home, nose to the east: right is south.
        pilot.state(true, 2.0, 11.0, 0.0, 90.0)
        pilot.velocity(Velocity(0.0, -1.0, 0.0, 10.0)); pass(50)
        assertEquals(0.0, air.sent.last().right, 0.0)
        assertEquals(10.0, air.sent.last().yawRate, 0.0)
        pilot.velocity(Velocity(0.0, 1.0, 0.0, 0.0)); pass(50)
        assertEquals(1.0, air.sent.last().right, 1e-9)
    }

    @Test
    fun staleStateStopsTheAircraft() {
        engage()
        repeat(30) { now += 50; pilot.velocity(Velocity(1.0, 0.0, 0.0, 0.0)); pilot.tick() }
        assertEquals(Velocity.ZERO, air.sent.last())
    }

    @Test
    fun landAndHomeGiveUpTheSticksFirst() {
        engage()
        pilot.goHome { replies += it }
        assertEquals(listOf("enable", "disable", "home"), air.calls)
        assertFalse(pilot.engaged)
    }

    @Test
    fun landingWorksEvenWhenTheRemoteHasControl() {
        engage()
        pilot.remoteStick(300)
        pilot.land { replies += it }
        // The person holding the remote decides, not the computer.
        assertEquals("the remote has control, unlock on the phone", replies.last())
    }

    @Test
    fun aRefusedEngageIsReported() {
        air.acceptStick = false
        engage()
        assertEquals("refused", replies.last())
        assertFalse(pilot.engaged)
    }

    @Test
    fun aBlockedTakeOffNeverReachesTheAircraft() {
        blocked = "the simulator is not on"
        pilot.takeOff { replies += it }
        assertEquals("the simulator is not on", replies.last())
        assertTrue(air.calls.isEmpty())
        blocked = null
        pilot.takeOff { replies += it }
        assertEquals(listOf("takeoff"), air.calls)
    }

    @Test
    fun aMissionNeedsWhatATakeOffNeeds() {
        var started = 0
        blocked = "the simulator is not on"
        pilot.mission({ replies += it }) { started++ }
        blocked = null
        flying()
        pilot.mission({ replies += it }) { started++ }
        assertEquals(listOf("the simulator is not on", "already flying"), replies)
        pilot.state(airborne = false, altitude = 0.0, north = 0.0, east = 0.0, heading = 0.0)
        pilot.mission({ replies += it }) { started++ }
        assertEquals(1, started)
    }

    @Test
    fun aMissionThePersonStoppedIsNotGoneOnWith() {
        var resumed = 0
        pilot.goOn({ replies += it }) { resumed++ }
        assertTrue(pilot.missionInterrupted("button on the remote"))
        assertFalse(pilot.missionInterrupted("button on the remote"))
        pilot.goOn({ replies += it }) { resumed++ }
        pilot.mission({ replies += it }) { resumed++ }
        assertEquals(1, resumed)
        assertEquals(listOf<String?>(Pilot.LATCHED, Pilot.LATCHED), replies)
        pilot.unlock()
        pilot.goOn({ replies += it }) { resumed++ }
        assertEquals(2, resumed)
    }

    /** The button was pressed, the mission went on, and then the person moved a stick: that has to count too. */
    @Test
    fun aMissionIsAskedToStopUntilItDoes() {
        pilot.missionInterrupted("button on the remote")
        assertTrue(pilot.pauseMission("EXECUTING"))
        now += 100
        assertFalse(pilot.pauseMission("EXECUTING"))
        now += Pilot.PAUSE_AGAIN_MS
        assertTrue(pilot.pauseMission("EXECUTING"))
        now += Pilot.PAUSE_AGAIN_MS
        assertFalse(pilot.pauseMission("INTERRUPTED"))
        assertTrue(pilot.pauseMission("ENTER_WAYLINE"))
    }

    @Test
    fun theCameraAnswersWhoeverFlies() {
        engage()
        pilot.remoteStick(300)
        air.calls.clear()
        pilot.record(true) { replies += it }
        pilot.cameraMode(true) { replies += it }
        assertEquals(listOf("record true", "video true"), air.calls)
    }

    @Test
    fun gimbalIsClamped() {
        flying()
        pilot.gimbalPitch(-120.0) { replies += it }
        assertEquals("gimbal -90.0", air.calls.last())
    }
}
