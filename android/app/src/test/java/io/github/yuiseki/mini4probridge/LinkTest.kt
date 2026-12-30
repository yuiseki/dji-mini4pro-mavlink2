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
    fun nv21TakesTheMeanOfThePixelsItStandsFor() {
        // 8x4 picture, step 2 -> 4x2
        val w = 8
        val h = 4
        val src = ByteArray(1 + w * h * 3 / 2) { it.toByte() } // starts at offset 1
        val out = Nv21.shrink(src, 1, w * h * 3 / 2, w, h, 4)!!
        assertEquals(4, out.width)
        assertEquals(2, out.height)
        // 1, 2, 9, 10 -> 5.5; chroma V 33, 35, 41, 43 and U one more
        val y = byteArrayOf(6, 8, 10, 12, 22, 24, 26, 28)
        val vu = byteArrayOf(38, 39, 42, 43)
        assertArrayEquals(y + vu, out.data)
    }

    @Test
    fun nv21BrightnessIsNotSigned() {
        val out = Nv21.shrink(ByteArray(24 * 12 * 3 / 2) { 200.toByte() }, 0, 24 * 12 * 3 / 2, 24, 12, 12)!!
        assertTrue(out.data.all { it == 200.toByte() })
    }

    @Test
    fun nv21ThreeToTwo() {
        // Brightness rises by 10 a column, so the new pixels are at 1/3, 5/3, 10/3, ... of the old ones; V is 50, U 90.
        val w = 12
        val src = ByteArray(w * 12 * 3 / 2) { if (it < w * 12) (it % w * 10).toByte() else if (it % 2 == 0) 50 else 90 }
        val out = Nv21.shrink(src, 0, src.size, w, 12, 8)!!
        assertEquals(8 to 8, out.width to out.height)
        assertEquals(listOf(3, 17, 33, 47, 63, 77, 93, 107), out.data.take(8).map { it.toInt() and 255 })
        assertTrue((64 until 96).all { out.data[it].toInt() == if (it % 2 == 0) 50 else 90 })
        assertEquals(1280 to 720, Nv21.shrink(ByteArray(1920 * 1080 * 3 / 2), 0, 1920 * 1080 * 3 / 2, 1920, 1080, 1280)!!.let { it.width to it.height })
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
    fun videoIsSentOnlyWhenAskedFor() {
        val wishes = java.util.concurrent.LinkedBlockingQueue<String>()
        val server = LinkServer(0, "secret", { 42L }, {}, InetAddress.getLoopbackAddress(), video = { wishes += "$it" })
        server.start()
        fun next() = wishes.poll(3, java.util.concurrent.TimeUnit.SECONDS)
        val s = connect(server, "HITL1 secret\n")
        val input = DataInputStream(s.getInputStream())
        assertEquals("""{"link":1,"h264":1}""", String(read(input).body))
        assertEquals("null", next()) // a new computer begins with JPEG
        val out = java.io.DataOutputStream(s.getOutputStream())
        out.writeByte('M'.code); out.writeInt(960); out.writeInt(2500)
        assertEquals("${VideoWish(960, 2500)}", next())
        assertTrue(server.sendVideo(byteArrayOf(5), true, 8L))
        val m = read(input)
        assertEquals('F', m.type)
        assertEquals(8L, m.time)
        assertArrayEquals(byteArrayOf(1, 5), m.body)
        out.writeByte('M'.code); out.writeInt(0); out.writeInt(0)
        assertEquals("null", next())
        server.stop()
    }

    @Test
    fun aVideoThatFallsBehindStartsAgainAtAKeyFrame() {
        val box = Outbox()
        assertTrue(!box.video(byteArrayOf(0), false, 0)) // nothing to build on
        assertTrue(box.video(byteArrayOf(1), true, 1))
        (2..4).forEach { assertTrue(box.video(byteArrayOf(it.toByte()), false, it.toLong())) }
        assertTrue(!box.video(byteArrayOf(5), false, 5)) // too many wait: all go
        assertTrue(!box.video(byteArrayOf(6), false, 6))
        assertTrue(box.video(byteArrayOf(7), true, 7))
        assertTrue(box.video(byteArrayOf(8), false, 8))
        assertEquals(listOf(7L, 8L), listOf(box.take()!!.time, box.take()!!.time))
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
