package io.github.yuiseki.mini4probridge

/**
 * How much the computer may do. Used by the buttons of [MonitorActivity] and by phone.sh; other limits can be given by
 * hand, see [MacLink]. [MISSIONS] and [SURVEY] work from the phone's screen only.
 */
enum class Preset(val limits: Limits?, val real: Boolean, val mission: MissionLimits? = null) {
    READ(null, false),
    SIM(Limits(horizontal = 0.5, vertical = 0.5, yawRate = 25.0, floor = 1.0, ceiling = 6.0, radius = 15.0), false),
    FLY(NEAR, true),
    MISSIONS(NEAR, true, MissionLimits(lowest = 5.0, height = 25.0, radius = 25.0, speed = 3.0, points = 30)),

    /** A larger place, seen from high up: 40 m keeps 30 m from people, cars and houses below, also from a 10 m bank. */
    SURVEY(NEAR, true, MissionLimits(lowest = 40.0, height = 55.0, radius = 150.0, speed = 5.0, points = 120)),
}

private val NEAR = Limits(horizontal = 1.0, vertical = 0.5, yawRate = 30.0, floor = 1.0, ceiling = 10.0, radius = 10.0)
