package io.github.yuiseki.mini4probridge

import java.util.Locale

/** What is known right now. Null is unknown, and is shown as unknown. */
data class Reading(
    val aircraft: Boolean = false,
    val flying: Boolean = false,
    val motors: Boolean = false,
    val mode: String? = null,
    /** The app has the sticks, going by the aircraft. */
    val stickMode: Boolean = false,
    val altitude: Double? = null,
    val speed: Double? = null,
    val distance: Double? = null,
    val battery: Int? = null,
    val batteryTemperature: Double? = null,
    val remoteBattery: Int? = null,
    val phoneBattery: Int? = null,
    val satellites: Int? = null,
    val signal: Int? = null,
    val wind: Double? = null,
    val homeHeight: Int? = null,
    val homeKnown: Boolean? = null,
    /** Landing stopped just above the ground, and waits for a person to say that it may go on. */
    val landingWaits: Boolean = false,
    /** The aircraft itself says so, and may land or go home by itself. Its battery can be cool all the same. */
    val tooHot: Boolean = false,
    /** Strength of the phone's Wi-Fi in dBm. */
    val wifi: Int? = null,
)

data class LinkStatus(
    val running: Boolean = false,
    val client: Boolean = false,
    val fly: Boolean = false,
    val real: Boolean = false,
    val simulated: Boolean = false,
    val engaged: Boolean = false,
    val latched: Boolean = false,
    /** See [LinkDelay]. */
    val delayMs: Int? = null,
)

enum class Tone { PLAIN, MAC, REMOTE, WARN, BAD }

data class Cell(val name: String, val value: String, val unit: String = "", val tone: Tone = Tone.PLAIN)

data class Screen(
    val who: String,
    val detail: String,
    val tone: Tone,
    val altitude: String,
    /** The first two of these and of [signal] are the ones to look at in the air. */
    val battery: List<Cell>,
    val signal: List<Cell>,
    val rest: List<Cell>,
    val warnings: List<String>,
    /** Starting or stopping the link is safe: nothing is in the air. */
    val mayRestart: Boolean,
)

/** Decides what the person with the remote reads on the phone. Free of Android, so it can be tested. */
object Monitor {
    /** Above this going home climbs higher than planned for the flights here. */
    const val HOME_HEIGHT = 60
    private const val SILENT = 1500
    private const val TOO_HOT = "AIRCRAFT TOO HOT: land and switch it off"

    fun of(r: Reading, link: LinkStatus): Screen {
        val seen = if (r.aircraft) r else Reading(remoteBattery = r.remoteBattery, phoneBattery = r.phoneBattery, wifi = r.wifi)
        val (who, detail, tone) = who(seen, link)
        return Screen(
            who, detail, tone,
            one(seen.altitude),
            listOf(
                Cell("AIRCRAFT", whole(seen.battery), "%", low(seen.battery, 25, 40)),
                Cell("REMOTE", whole(seen.remoteBattery), "%", low(seen.remoteBattery, 30, 45)),
                Cell("PHONE", whole(seen.phoneBattery), "%", low(seen.phoneBattery, 15, 30)),
                Cell("AIRCRAFT TEMP", one(seen.batteryTemperature), "°C", heat(seen.batteryTemperature)),
            ),
            listOf(
                Cell("AIRCRAFT", whole(seen.signal), "%", low(seen.signal, 40, 70)),
                delay(link),
                Cell("WI-FI", whole(seen.wifi), "dBm", low(seen.wifi, -70, -60)),
                Cell("GPS", whole(seen.satellites), tone = low(seen.satellites, 8, 12)),
            ),
            listOf(
                Cell("SPEED", one(seen.speed), "m/s"),
                Cell("FROM TAKE-OFF", one(seen.distance), "m"),
                Cell("WIND", one(seen.wind), "m/s", high(seen.wind, 8.0, 5.0)),
                Cell("RETURN AT", whole(seen.homeHeight), "m", if ((seen.homeHeight ?: 0) > HOME_HEIGHT) Tone.WARN else Tone.PLAIN),
                mac(link),
            ),
            (listOfNotNull(TOO_HOT.takeIf { seen.tooHot }, silent(link)) + warnings(seen)).take(3),
            !seen.flying && !seen.motors && !link.engaged,
        )
    }

    private fun who(r: Reading, link: LinkStatus): Triple<String, String, Tone> = when {
        !r.aircraft -> Triple("No aircraft", "Check the aircraft's power and the cable to the remote", Tone.BAD)
        link.engaged -> Triple("COMPUTER is flying", "To take over: press pause once, briefly, or move a stick", Tone.MAC)
        r.stickMode && r.flying -> Triple("The app still holds the sticks", "Press pause once, briefly. If that fails: mode switch to S, then straight back to N", Tone.BAD)
        r.flying && r.landingWaits -> Triple("Landing waits for you", "If it is clear below, hold the left stick down", Tone.WARN)
        r.flying && r.mode == "Landing" -> Triple("Landing by itself", "If it stops and beeps, hold the left stick down", Tone.REMOTE)
        r.mode == "F-WP" -> Triple("Flying a mission", "To stop: press pause once, briefly", Tone.MAC)
        r.flying && r.mode == "TakeOff" -> Triple("Taking off by itself", "To stop: press pause once, briefly", Tone.REMOTE)
        r.flying && r.mode?.filter(Char::isLetter)?.startsWith("GoHome", true) == true ->
            Triple("Returning home by itself", "To stop: press pause once, briefly", Tone.REMOTE)
        r.flying -> Triple("YOU are flying", if (link.latched) "To land: hold the left stick down" else "Let go of the sticks and it hovers", Tone.REMOTE)
        r.motors -> Triple("Propellers turning", "Keep away", Tone.WARN)
        else -> Triple("On the ground", if (link.latched) "The computer is locked out" else "Stand 5 m away before take-off", Tone.PLAIN)
    }

    /** A mission goes on without the computer, and everything else stops: either way the remote is what counts. */
    private fun silent(s: LinkStatus) = s.delayMs?.takeIf { s.client && it >= SILENT }?.let { "Computer silent for ${it / 1000} s: the remote still works" }

    private fun delay(s: LinkStatus): Cell {
        val ms = s.delayMs?.takeIf { s.client } ?: return Cell("COMPUTER", "-")
        return if (ms >= SILENT) Cell("COMPUTER", "${ms / 1000}", "s", Tone.BAD)
        else Cell("COMPUTER", "$ms", "ms", high(ms.toDouble(), 300.0, 150.0))
    }

    private fun heat(v: Double?) = if (v != null && v < 10) Tone.BAD else high(v, 55.0, 50.0)

    private fun mac(s: LinkStatus) = when {
        !s.running && !s.client -> Cell("COMPUTER", "OFF")
        !s.client -> Cell("COMPUTER", "WAITING", tone = Tone.WARN)
        !s.fly -> Cell("COMPUTER", "VIEW ONLY")
        s.latched -> Cell("COMPUTER", "LOCKED", tone = Tone.REMOTE)
        !s.real -> Cell("COMPUTER", "SIM ONLY")
        else -> Cell("COMPUTER", "MAY FLY", tone = Tone.MAC)
    }

    private fun warnings(r: Reading): List<String> = listOfNotNull(
        "Remote battery ${r.remoteBattery}%: land and charge".takeIf { (r.remoteBattery ?: 100) < 30 },
        "Aircraft battery ${r.battery}%: land".takeIf { (r.battery ?: 100) < 25 },
        "Phone battery ${r.phoneBattery}%".takeIf { (r.phoneBattery ?: 100) < 15 },
        "Only ${r.satellites} satellites: it may drift".takeIf { (r.satellites ?: 99) < 8 },
        "Wind ${one(r.wind)} m/s: think of landing".takeIf { (r.wind ?: 0.0) >= 8 },
        "Aircraft battery at ${one(r.batteryTemperature)} °C".takeIf { r.batteryTemperature?.let { it > 55 || it < 10 } == true },
        "No home point yet: wait for GPS".takeIf { r.homeKnown == false },
        "Return height is still ${r.homeHeight} m".takeIf { !r.flying && !r.motors && (r.homeHeight ?: 0) > HOME_HEIGHT },
    )

    private fun one(v: Double?) = v?.let { String.format(Locale.US, "%.1f", it).replace("-0.0", "0.0") } ?: "-"
    private fun whole(v: Int?) = v?.toString() ?: "-"
    private fun low(v: Int?, bad: Int, warn: Int) = if (v == null) Tone.PLAIN else if (v < bad) Tone.BAD else if (v < warn) Tone.WARN else Tone.PLAIN
    private fun high(v: Double?, bad: Double, warn: Double) = if (v == null) Tone.PLAIN else if (v >= bad) Tone.BAD else if (v >= warn) Tone.WARN else Tone.PLAIN
}
