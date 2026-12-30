package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ObstaclesTest {
    private var now = 0L
    private val last = Obstacles { now }

    @Test
    fun whatDjiSaysGoesOnUnchanged() {
        last.heard(90, listOf(1200, 60000, 0, 3400), 5000, 700)
        assertEquals("""{"Obstacles":{"interval":90,"around":[1200,60000,0,3400],"up":5000,"down":700,"age":0}}""", LinkJson.of(mapOf("Obstacles" to last.now())))
    }

    /** DJI says nothing while nothing changes. An old distance is told with its age, and goes with the aircraft. */
    @Test
    fun theAgeIsToldAndNothingOutlivesTheAircraft() {
        assertNull(last.now())
        last.heard(90, listOf(1200, 1200, 1200, 1200), 5000, 700)
        now = 700
        assertEquals(700L, last.now()!!.age)
        last.heard(90, listOf(900, 1200, 1200, 1200), 5000, 700)
        assertEquals(0L, last.now()!!.age)
        last.forget()
        assertNull(last.now())
    }

    @Test
    fun missingValuesAreMissing() {
        last.heard(null, null, null, null)
        assertEquals("""{"interval":null,"around":null,"up":null,"down":null,"age":0}""", last.now().toString())
    }

    /** Without an aircraft the SDK says that all is off. It says the true thing before it says that the aircraft is there. */
    @Test
    fun allOffIsNotKnown() {
        assertNull(avoidance(mapOf("type" to "CLOSE", "horizontal" to false, "up" to false, "seesAhead" to false, "brakeAt" to 0.0)))
        assertNull(avoidance(mapOf("type" to null, "horizontal" to null)))
        assertEquals("""{"type":"BRAKE","horizontal":true,"up":false}""", avoidance(mapOf("type" to "BRAKE", "horizontal" to true, "up" to false)))
    }
}
