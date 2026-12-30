package io.github.yuiseki.mini4probridge

import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.BufferedOutputStream
import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.nio.ByteBuffer
import java.security.MessageDigest

class OutMessage(val type: Char, val time: Long, val body: ByteArray)

/**
 * What waits to be sent. Small messages keep their order and go first; of the pictures
 * only the newest waits, so a slow network makes the video jump instead of lag.
 * A video has pictures that build on the one before. When too many wait, all of them go, and it starts again at a key frame.
 */
class Outbox(private val maxMessages: Int = 200) {
    private val lock = Object()
    private val messages = ArrayDeque<OutMessage>()
    private var picture: OutMessage? = null
    private val video = ArrayDeque<OutMessage>()
    private var broken = true
    private var closed = false

    var droppedPictures = 0
        private set

    fun message(type: Char, body: ByteArray, time: Long) = synchronized(lock) {
        if (messages.size >= maxMessages) messages.removeFirst()
        messages.addLast(OutMessage(type, time, body))
        lock.notifyAll()
    }

    fun picture(jpeg: ByteArray, time: Long) = synchronized(lock) {
        if (picture != null) droppedPictures++
        picture = OutMessage('J', time, jpeg)
        lock.notifyAll()
    }

    /** False: this one is lost, and nothing can be shown before the next key frame. */
    fun video(coded: ByteArray, key: Boolean, time: Long): Boolean = synchronized(lock) {
        if (key) broken = false else if (video.size >= MAX_VIDEO) broken = true
        if (key && video.size >= MAX_VIDEO || broken) {
            droppedPictures += video.size
            video.clear()
        }
        if (broken) {
            droppedPictures++
            return false
        }
        video.addLast(OutMessage('F', time, byteArrayOf(if (key) 1 else 0) + coded))
        lock.notifyAll()
        return true
    }

    /** Waits for the next message. Null once closed. */
    fun take(): OutMessage? = synchronized(lock) {
        while (!closed && messages.isEmpty() && picture == null && video.isEmpty()) lock.wait()
        if (closed) return null
        messages.removeFirstOrNull() ?: video.removeFirstOrNull() ?: picture.also { picture = null }
    }

    fun close() = synchronized(lock) {
        closed = true
        lock.notifyAll()
    }

    private companion object {
        const val MAX_VIDEO = 4
    }
}

/** What the computer wants to see. No wish: single JPEGs, as at the start. */
data class VideoWish(val width: Int, val kbits: Int)

/** Takes what the computer asks for. Called on the connection's own thread. */
interface CommandSink {
    fun velocity(seq: Int, v: Velocity)
    fun action(seq: Int, name: String, value: Double)
    fun file(seq: Int, name: String, data: ByteArray)
    fun disconnected()
}

/**
 * Sends pictures and telemetry to one computer over TCP. Without a [commands] sink the computer
 * can send a ping to compare clocks and nothing else, so nothing that arrives here can reach the
 * aircraft. Any byte that is not understood ends the connection.
 *
 * The computer opens with "HITL1 <token>\n". After that every message to it is
 * length (int), type (one byte), time (long, [clock]), body; big endian.
 * H hello, J a JPEG, F a picture of an H.264 video (one byte, 1 for a key frame, then Annex B), T telemetry, E an event, P the answer to a ping.
 * A ping is 'P' and 8 bytes, which come back as the body.
 * 'M', width (int), kbit/s (int) asks for H.264, and again for a key frame; 0 and 0 for JPEG. Nobody gets it without asking.
 *
 * With a sink there are three more, and R answers them:
 * 'V', seq (int), forward, right, up (m/s), yaw rate (deg/s) as doubles
 * 'A', seq (int), value (double), length (one byte), name
 * 'K', seq (int), size (int, up to [MAX_FILE]), length (one byte), name, the file: a mission
 */
class LinkServer(
    port: Int,
    private val token: String,
    private val clock: () -> Long,
    private val log: (String) -> Unit,
    address: InetAddress? = null,
    private val commands: CommandSink? = null,
    private val video: ((VideoWish?) -> Unit)? = null,
) {
    private val listener = ServerSocket(port, 1, address)
    val port: Int get() = listener.localPort

    private class Client(val socket: Socket, val box: Outbox)

    @Volatile
    private var client: Client? = null

    val hasClient: Boolean get() = client != null

    private val delay = LinkDelay()

    /** See [LinkDelay]. */
    val delayMs: Int? get() = if (hasClient) delay.ms(clock()) else null

    fun start() = thread("link-accept") {
        while (!listener.isClosed) {
            val socket = try { listener.accept() } catch (e: IOException) { break }
            thread("link-client") { handle(socket) }
        }
    }

    fun stop() {
        listener.close()
        client?.let { drop(it) }
    }

    fun sendMessage(type: Char, body: ByteArray) {
        client?.box?.message(type, body, clock())
    }

    fun sendPicture(jpeg: ByteArray, time: Long) {
        client?.box?.picture(jpeg, time)
    }

    /** False when it was left out. */
    fun sendVideo(coded: ByteArray, key: Boolean, time: Long): Boolean = client?.box?.video(coded, key, time) ?: true

    private fun handle(socket: Socket) {
        var mine: Client? = null
        try {
            socket.tcpNoDelay = true
            // A few pictures at most: what waits in a big buffer arrives seconds late on a slow network.
            socket.sendBufferSize = 48 * 1024
            socket.soTimeout = 3000
            val input = DataInputStream(socket.getInputStream())
            val expected = "HITL1 $token\n".toByteArray()
            val hello = ByteArray(expected.size)
            // Reads byte by byte up to the newline, so that a short wrong token is refused at once.
            var n = 0
            while (n < hello.size) {
                hello[n] = input.readByte()
                if (hello[n++] == '\n'.code.toByte()) break
            }
            if (n != hello.size || !MessageDigest.isEqual(hello, expected)) {
                log("refused ${socket.inetAddress}")
                return
            }
            socket.soTimeout = 0
            val c = Client(socket, Outbox())
            synchronized(this) {
                client?.let { drop(it) }
                delay.reset()
                client = c
            }
            video?.invoke(null)
            mine = c
            log("connected ${socket.inetAddress}")
            c.box.message('H', (if (video == null) "{\"link\":1}" else "{\"link\":1,\"h264\":1}").toByteArray(), clock())
            thread("link-send") { send(c) }
            while (true) {
                val kind = input.readByte().toInt().toChar()
                if (kind == 'P') {
                    val sent = ByteArray(8).also { input.readFully(it) }
                    c.box.message('P', sent, clock())
                    if (client === c) delay.ping(ByteBuffer.wrap(sent).long, clock())
                } else if (kind == 'M' && video != null) {
                    val wish = VideoWish(input.readInt(), input.readInt())
                    if (client === c) video.invoke(wish.takeIf { it.kbits > 0 })
                } else if (kind == 'V' && commands != null) {
                    val seq = input.readInt()
                    val v = Velocity(input.readDouble(), input.readDouble(), input.readDouble(), input.readDouble())
                    if (client === c) commands.velocity(seq, v)
                } else if (kind == 'A' && commands != null) {
                    val seq = input.readInt()
                    val value = input.readDouble()
                    val name = String(ByteArray(input.readUnsignedByte()).also { input.readFully(it) })
                    if (client === c) commands.action(seq, name, value)
                } else if (kind == 'K' && commands != null) {
                    val seq = input.readInt()
                    val size = input.readInt()
                    val name = String(ByteArray(input.readUnsignedByte()).also { input.readFully(it) })
                    if (size !in 0..MAX_FILE) {
                        log("a file of $size bytes, closing")
                        break
                    }
                    val data = ByteArray(size).also { input.readFully(it) }
                    if (client === c) commands.file(seq, name, data)
                } else {
                    log("unexpected data, closing")
                    break
                }
            }
        } catch (e: IOException) {
            log("connection ended: $e")
        } finally {
            mine?.let { drop(it) }
            socket.close()
        }
    }

    private fun send(c: Client) {
        try {
            val out = DataOutputStream(BufferedOutputStream(c.socket.getOutputStream(), 1 shl 16))
            while (true) {
                val m = c.box.take() ?: break
                out.writeInt(m.body.size)
                out.writeByte(m.type.code)
                out.writeLong(m.time)
                out.write(m.body)
                out.flush()
            }
        } catch (e: IOException) {
            log("send ended: $e")
        } finally {
            drop(c)
        }
    }

    private fun drop(c: Client) {
        val wasCurrent = synchronized(this) { (client === c).also { if (it) client = null } }
        c.box.close()
        c.socket.close()
        if (wasCurrent) commands?.disconnected()
    }

    private fun thread(name: String, block: () -> Unit) {
        Thread(block, name).apply { isDaemon = true }.start()
    }

    companion object {
        const val MAX_FILE = 2_000_000
    }
}
