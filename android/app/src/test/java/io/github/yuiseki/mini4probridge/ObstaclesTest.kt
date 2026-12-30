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
        assertEquals("""{"Obstacles":{"interval":90,"around":[1200,60000,0,3400],"up":5000,"down":700}}""", LinkJson.of(mapOf("Obstacles" to last.now())))
    }

    /** An old distance looks like a free way when something has come near since. */
    @Test
    fun anOldOneIsNotToldAnyMore() {
        assertNull(last.now())
        last.heard(90, listOf(1200, 1200, 1200, 1200), 5000, 700)
        now = 500
        assertEquals(700, last.now()!!.down)
        now = 501
        assertNull(last.now())
    }

    @Test
    fun missingValuesAreMissing() {
        last.heard(null, null, null, null)
        assertEquals("""{"interval":null,"around":null,"up":null,"down":null}""", last.now().toString())
    }
}
