package io.github.yuiseki.mini4probridge

/** What the computer may do, by place. FIELD is for a ground where 40 m around the take-off place are clear of other people and their things, so that 30 m always remain (Civil Aeronautics Act, art. 132-86). Used by the buttons of [MonitorActivity] and by phone.sh. */
enum class Preset(val limits: Limits?, val real: Boolean, val mission: MissionLimits? = null) {
    READ(null, false),
    SIM(Limits(horizontal = 0.5, vertical = 0.5, yawRate = 25.0, floor = 1.0, ceiling = 6.0, radius = 15.0), false),
    GARDEN(Limits(horizontal = 0.3, vertical = 0.3, yawRate = 20.0, floor = 1.0, ceiling = 4.0, radius = 2.0), true),
    FIELD(Limits(horizontal = 1.0, vertical = 0.5, yawRate = 30.0, floor = 1.0, ceiling = 10.0, radius = 10.0), true,
        MissionLimits(lowest = 5.0, height = 25.0, radius = 25.0, speed = 3.0, points = 30)),
}
