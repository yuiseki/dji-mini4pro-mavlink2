package io.github.yuiseki.mini4probridge

import org.w3c.dom.Element
import org.w3c.dom.Node
import java.io.InputStream
import java.util.zip.ZipInputStream
import javax.xml.parsers.DocumentBuilderFactory
import kotlin.math.cos
import kotlin.math.hypot

/** Metres above take-off, metres from the home point, m/s. The points include the one above the take-off place. */
data class MissionLimits(val lowest: Double, val height: Double, val radius: Double, val speed: Double, val points: Int)

/**
 * Reads the file the aircraft would fly, and says what speaks against it outside the simulator.
 * A mission flies outside [Limits], and the computer that made it may be wrong, so the phone looks for itself.
 * What it does not know, it refuses. Free of Android and SDK classes, so it can be tested.
 */
object MissionCheck {
    private const val MAX_TEXT = 4 * 1024 * 1024
    private const val METRES_PER_DEGREE = 111_195.0
    private val ACTIONS = setOf("gimbalRotate", "hover", "takePhoto")

    /** Null when it may fly. */
    fun refuse(kmz: InputStream, limits: MissionLimits, home: Pair<Double, Double>?, returnHeight: Int?): String? {
        return try {
            wrong(waylines(kmz) ?: return "no waylines in the file", limits, home, returnHeight)
        } catch (e: Exception) {
            "the mission cannot be read: ${e.message}"
        }
    }

    private fun waylines(kmz: InputStream): Element? = ZipInputStream(kmz).use { zip ->
        generateSequence { zip.nextEntry }.firstOrNull { it.name == "wpmz/waylines.wpml" } ?: return null
        val text = java.io.ByteArrayOutputStream()
        val part = ByteArray(64 * 1024)
        while (true) {
            val n = zip.read(part)
            if (n < 0) break
            text.write(part, 0, n)
            require(text.size() <= MAX_TEXT) { "too large" }
        }
        val body = text.toByteArray()
        require("<!" !in String(body, Charsets.UTF_8)) { "a declaration in it" }
        DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(body.inputStream()).documentElement
    }

    private fun wrong(root: Element, limits: MissionLimits, home: Pair<Double, Double>?, returnHeight: Int?): String? {
        fun only(name: String, vararg allowed: String): String? {
            val found = root.all("wpml:$name").map { it.textContent.trim() }
            return if (found.isNotEmpty() && found.all { it in allowed }) null else "$name is ${found.ifEmpty { "missing" }}"
        }
        // When the remote is lost it comes home; heights count from the take-off place.
        (only("exitOnRCLost", "executeLostAction") ?: only("executeRCLostAction", "goBack") ?: only("finishAction", "noAction", "goHome")
            ?: only("flyToWaylineMode", "safely") ?: only("executeHeightMode", "relativeToStartPoint"))?.let { return it }
        if (root.all("Folder").size != 1) return "not exactly one route"
        val points = root.all("Placemark")
        if (points.isEmpty() || points.size > limits.points) return "${points.size} points, allowed ${limits.points}"
        for (name in listOf("globalTransitionalSpeed", "autoFlightSpeed", "waypointSpeed")) {
            val speeds = root.all("wpml:$name").map { it.number() }
            if (speeds.size != if (name == "waypointSpeed") points.size else 1) return "$name is missing"
            speeds.firstOrNull { !(it > 0 && it <= limits.speed) }?.let { return "speed $it m/s, allowed ${limits.speed}" }
        }
        root.all("wpml:actionActuatorFunc").map { it.textContent.trim() }.firstOrNull { it !in ACTIONS }?.let { return "action $it" }
        // The file by itself is fine. From here on it is about this flight.
        if (home == null) return "no home point yet"
        if (returnHeight == null) return "the return height is not known"
        if (returnHeight > Monitor.HOME_HEIGHT || returnHeight < limits.height) return "the return height is $returnHeight m, set it to ${Monitor.HOME_HEIGHT} m on the phone"
        points.forEachIndexed { i, p ->
            val height = p.one("wpml:executeHeight").number()
            if (!(height >= limits.lowest && height <= limits.height)) return "point $i: height $height m, allowed ${limits.lowest} to ${limits.height}"
            val (east, north) = p.one("coordinates").textContent.trim().split(",").map { it.toDouble() }
            val away = hypot((north - home.first) * METRES_PER_DEGREE, (east - home.second) * METRES_PER_DEGREE * cos(Math.toRadians(home.first)))
            if (!(away <= limits.radius)) return "point $i: ${away.toInt()} m away, allowed ${limits.radius.toInt()}"
        }
        return null
    }

    private fun Element.all(name: String): List<Element> = getElementsByTagName(name).let { l -> (0 until l.length).map { l.item(it) as Node as Element } }
    private fun Element.one(name: String) = all(name).also { require(it.size == 1) { "$name ${it.size} times" } }.first()
    private fun Element.number() = textContent.trim().toDouble()
}
