package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.DataInputStream
import java.io.EOFException
import java.io.IOException
import java.net.InetAddress
import java.net.Socket

class LinkTest {
    @Test
    fun nv21KeepsEveryNthPixelAndItsChroma() {
        // 8x4 picture, step 2 -> 4x2
        val w = 8
        val h = 4
        val src = ByteArray(1 + w * h * 3 / 2) { it.toByte() } // starts at offset 1
        val out = Nv21.shrink(src, 1, w * h * 3 / 2, w, h, 4)!!
        assertEquals(4, out.width)
        assertEquals(2, out.height)
        val y = byteArrayOf(1, 3, 5, 7, 17, 19, 21, 23)
        // chroma starts at 1+32=33; pairs at 33,34 and 37,38
        val vu = byteArrayOf(33, 34, 37, 38)
        assertArrayEquals(y + vu, out.data)
    }

    @Test
    fun nv21DropsAShortBuffer() {
        assertNull(Nv21.shrink(ByteArray(10), 0, 10, 8, 4, 4))
    }

    @Test
    fun nv21FullHdBecomes640x360() {
        val out = Nv21.shrink(ByteArray(1920 * 1080 * 3 / 2), 0, 1920 * 1080 * 3 / 2, 1920, 1080, 640)!!
        assertEquals(640 to 360, out.width to out.height)
        assertEquals(640 * 360 * 3 / 2, out.data.size)
    }

    @Test
    fun jsonKeepsNumbersStructsAndQuotesTheRest() {
        val json = LinkJson.of(linkedMapOf("a" to 1.5, "b" to true, "c" to "x\"y\n", "d" to null, "e" to Struct(), "f" to Double.NaN))
        assertEquals("""{"a":1.5,"b":true,"c":"x\"y\u000a","d":null,"e":{"pitch":1},"f":null}""", json)
    }

    private class Struct { override fun toString() = """{"pitch":1}""" }

    private fun serve(block: (LinkServer) -> Unit) {
        val server = LinkServer(0, "secret", { 42L }, {}, InetAddress.getLoopbackAddress())
        server.start()
        try { block(server) } finally { server.stop() }
    }

    private fun connect(server: LinkServer, hello: String) = Socket(InetAddress.getLoopbackAddress(), server.port).apply {
        soTimeout = 3000
        getOutputStream().write(hello.toByteArray())
    }

    private class Msg(val type: Char, val time: Long, val body: ByteArray)

    private fun read(input: DataInputStream): Msg {
        val n = input.readInt()
        val type = input.readByte().toInt().toChar()
        val time = input.readLong()
        return Msg(type, time, ByteArray(n).also { input.readFully(it) })
    }

    @Test
    fun wrongTokenGetsNothing() = serve { server ->
        val s = connect(server, "HITL1 nope\n")
        assertTrue(closed(DataInputStream(s.getInputStream())))
    }

    private fun closed(input: DataInputStream) = try {
        input.readByte(); false
    } catch (e: EOFException) { true } catch (e: IOException) { e !is java.net.SocketTimeoutException }

    @Test
    fun pingIsAnsweredWithTheSameIdAndPhoneTime() = serve { server ->
        val s = connect(server, "HITL1 secret\n")
        val input = DataInputStream(s.getInputStream())
        assertEquals('H', read(input).type)
        s.getOutputStream().write(byteArrayOf('P'.code.toByte(), 1, 2, 3, 4, 5, 6, 7, 8))
        val m = read(input)
        assertEquals('P', m.type)
        assertEquals(42L, m.time)
        assertArrayEquals(byteArrayOf(1, 2, 3, 4, 5, 6, 7, 8), m.body)
    }

    @Test
    fun anythingButAPingEndsTheConnection() = serve { server ->
        val s = connect(server, "HITL1 secret\n")
        val input = DataInputStream(s.getInputStream())
        read(input)
        s.getOutputStream().write("TAKEOFF".toByteArray())
        assertTrue(closed(input))
    }

    @Test
    fun commandsReachTheSinkOnlyWhenThereIsOne() {
        val got = java.util.concurrent.LinkedBlockingQueue<String>()
        val sink = object : CommandSink {
            override fun velocity(seq: Int, v: Velocity) { got += "$seq $v" }
            override fun action(seq: Int, name: String, value: Double) { got += "$seq $name $value" }
            override fun file(seq: Int, name: String, data: ByteArray) { got += "$seq $name ${data.toList()}" }
            override fun disconnected() { got += "gone" }
        }
        val server = LinkServer(0, "secret", { 42L }, {}, InetAddress.getLoopbackAddress(), sink)
        server.start()
        val s = connect(server, "HITL1 secret\n")
        val out = java.io.DataOutputStream(s.getOutputStream())
        out.writeByte('V'.code); out.writeInt(1)
        listOf(1.0, 2.0, 3.0, 4.0).forEach { out.writeDouble(it) }
        out.writeByte('A'.code); out.writeInt(2); out.writeDouble(-30.0); out.writeByte(6); out.writeBytes("gimbal")
        out.writeByte('K'.code); out.writeInt(3); out.writeInt(2); out.writeByte(5); out.writeBytes("a.kmz"); out.write(byteArrayOf(7, 8))
        fun next() = got.poll(3, java.util.concurrent.TimeUnit.SECONDS)
        assertEquals("1 ${Velocity(1.0, 2.0, 3.0, 4.0)}", next())
        assertEquals("2 gimbal -30.0", next())
        assertEquals("3 a.kmz [7, 8]", next())
        s.close()
        assertEquals("gone", next())
        server.stop()
    }

    @Test
    fun picturesAndTelemetryArrive() = serve { server ->
        val s = connect(server, "HITL1 secret\n")
        val input = DataInputStream(s.getInputStream())
        read(input)
        server.sendMessage('T', "{}".toByteArray())
        assertEquals("{}", String(read(input).body))
        server.sendPicture(byteArrayOf(9), 7L)
        val m = read(input)
        assertEquals('J', m.type)
        assertEquals(7L, m.time)
        assertArrayEquals(byteArrayOf(9), m.body)
    }

    @Test
    fun onlyTheNewestPictureWaits() {
        val box = Outbox(maxMessages = 2)
        box.picture(byteArrayOf(1), 1)
        box.picture(byteArrayOf(2), 2)
        listOf("a", "b", "c").forEach { box.message('E', it.toByteArray(), 3) }
        assertEquals("b", String(box.take()!!.body))
        assertEquals("c", String(box.take()!!.body))
        assertArrayEquals(byteArrayOf(2), box.take()!!.body)
        assertEquals(1, box.droppedPictures)
        box.close()
        assertNull(box.take())
    }
}
