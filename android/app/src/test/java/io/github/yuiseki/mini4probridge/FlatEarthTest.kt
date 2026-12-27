package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertEquals
import org.junit.Test

class FlatEarthTest {
    @Test
    fun northIsNotSideways() {
        val flat = FlatEarth()
        assertEquals(0.0 to 0.0, flat.metres(35.0, 139.0))
        val (n, e) = flat.metres(35.0001, 139.0)
        assertEquals(11.12, n, 0.01)
        assertEquals(0.0, e, 1e-9)
        assertEquals(9.11, flat.metres(35.0, 139.0001).second, 0.01)
    }
}
