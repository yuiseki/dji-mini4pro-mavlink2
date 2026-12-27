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
)

data class LinkStatus(
    val running: Boolean = false,
    val client: Boolean = false,
    val fly: Boolean = false,
    val real: Boolean = false,
    val simulated: Boolean = false,
    val engaged: Boolean = false,
    val latched: Boolean = false,
)

enum class Tone { PLAIN, MAC, REMOTE, WARN, BAD }

data class Cell(val name: String, val value: String, val unit: String = "", val tone: Tone = Tone.PLAIN)

data class Screen(
    val who: String,
    val detail: String,
    val tone: Tone,
    val altitude: String,
    val speed: String,
    val distance: String,
    val cells: List<Cell>,
    val warnings: List<String>,
    /** Starting or stopping the link is safe: nothing is in the air. */
    val mayRestart: Boolean,
)

/** Decides what the person with the remote reads on the phone. Free of Android, so it can be tested. */
object Monitor {
    /** Above this going home climbs higher than planned for the flights here. */
    const val HOME_HEIGHT = 60

    fun of(r: Reading, link: LinkStatus): Screen {
        val seen = if (r.aircraft) r else Reading(remoteBattery = r.remoteBattery, phoneBattery = r.phoneBattery)
        val (who, detail, tone) = who(seen, link)
        return Screen(
            who, detail, tone,
            one(seen.altitude), one(seen.speed), one(seen.distance),
            listOf(
                Cell("機体の電池", whole(seen.battery), "%", low(seen.battery, 25, 40)),
                Cell("RC の電池", whole(seen.remoteBattery), "%", low(seen.remoteBattery, 30, 45)),
                Cell("スマホの電池", whole(seen.phoneBattery), "%", low(seen.phoneBattery, 15, 30)),
                Cell("GPS", whole(seen.satellites), "個", low(seen.satellites, 8, 12)),
                Cell("電波", whole(seen.signal), "%", low(seen.signal, 40, 70)),
                Cell("風", one(seen.wind), "m/s", high(seen.wind, 8.0, 5.0)),
                Cell("RTH の高さ", whole(seen.homeHeight), "m", if ((seen.homeHeight ?: 0) > HOME_HEIGHT) Tone.WARN else Tone.PLAIN),
                mac(link),
            ),
            warnings(seen).take(3),
            !seen.flying && !seen.motors && !link.engaged,
        )
    }

    private fun who(r: Reading, link: LinkStatus): Triple<String, String, Tone> = when {
        !r.aircraft -> Triple("機体とつながっていません", "機体の電源と、RC とのケーブルを確認", Tone.BAD)
        link.engaged -> Triple("MacBook が操縦中", "取り戻す: 一時停止ボタンを短く 1 回、またはスティック", Tone.MAC)
        r.stickMode && r.flying -> Triple("操縦権がアプリに残っています", "一時停止ボタンを短く 1 回。だめならモードスイッチを S、すぐ N", Tone.BAD)
        r.flying && r.landingWaits -> Triple("着陸が止まって待っています", "下が安全なら、左スティックを下に倒し続ける", Tone.WARN)
        r.flying && r.mode == "Landing" -> Triple("自動で着陸中", "途中で止まって音が鳴ったら、左スティックを下に倒し続ける", Tone.REMOTE)
        r.mode == "F-WP" -> Triple("飛行計画を実行中", "止める: 一時停止ボタンを短く 1 回", Tone.MAC)
        r.flying && r.mode == "TakeOff" -> Triple("自動で離陸中", "止める: 一時停止ボタンを短く 1 回", Tone.REMOTE)
        r.flying && r.mode?.filter(Char::isLetter)?.startsWith("GoHome", true) == true ->
            Triple("自動で帰還中 (RTH)", "止める: 一時停止ボタンを短く 1 回", Tone.REMOTE)
        r.flying -> Triple("あなた (RC) が操縦中", if (link.latched) "着陸: 左スティックを下に倒し続ける" else "手を離すと、その場でホバリング", Tone.REMOTE)
        r.motors -> Triple("プロペラ回転中", "近づかない", Tone.WARN)
        else -> Triple("地上で待機", if (link.latched) "MacBook の操縦はロック中" else "飛ばす前に 5 m 以上離れる", Tone.PLAIN)
    }

    private fun mac(s: LinkStatus) = when {
        !s.running && !s.client -> Cell("MacBook", "停止中")
        !s.client -> Cell("MacBook", "接続待ち", tone = Tone.WARN)
        !s.fly -> Cell("MacBook", "受信のみ")
        s.latched -> Cell("MacBook", "ロック中", tone = Tone.REMOTE)
        !s.real -> Cell("MacBook", "模擬のみ")
        else -> Cell("MacBook", "操縦可", tone = Tone.MAC)
    }

    private fun warnings(r: Reading): List<String> = listOfNotNull(
        "RC の電池が残り ${r.remoteBattery}%。着陸して充電".takeIf { (r.remoteBattery ?: 100) < 30 },
        "機体の電池が残り ${r.battery}%。着陸".takeIf { (r.battery ?: 100) < 25 },
        "スマホの電池が残り ${r.phoneBattery}%".takeIf { (r.phoneBattery ?: 100) < 15 },
        "GPS が ${r.satellites} 個。その場に留まれないかもしれません".takeIf { (r.satellites ?: 99) < 8 },
        "風が ${one(r.wind)} m/s。着陸を検討".takeIf { (r.wind ?: 0.0) >= 8 },
        "機体の電池が ${one(r.batteryTemperature)} ℃".takeIf { r.batteryTemperature?.let { it > 55 || it < 10 } == true },
        "ホームポイントが未記録。GPS を待つ".takeIf { r.homeKnown == false },
        "RTH の高さが ${r.homeHeight} m のまま".takeIf { !r.flying && !r.motors && (r.homeHeight ?: 0) > HOME_HEIGHT },
    )

    private fun one(v: Double?) = v?.let { String.format(Locale.US, "%.1f", it).replace("-0.0", "0.0") } ?: "-"
    private fun whole(v: Int?) = v?.toString() ?: "-"
    private fun low(v: Int?, bad: Int, warn: Int) = if (v == null) Tone.PLAIN else if (v < bad) Tone.BAD else if (v < warn) Tone.WARN else Tone.PLAIN
    private fun high(v: Double?, bad: Double, warn: Double) = if (v == null) Tone.PLAIN else if (v >= bad) Tone.BAD else if (v >= warn) Tone.WARN else Tone.PLAIN
}
