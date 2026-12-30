package io.github.yuiseki.mini4probridge

/** Just enough JSON for telemetry. SDK structs already print themselves as JSON objects. */
object LinkJson {
    fun of(values: Map<String, Any?>): String =
        values.entries.joinToString(",", "{", "}") { (k, v) -> "${quote(k)}:${value(v)}" }

    /** Text that is JSON already, to be put inside another. */
    class Ready(private val text: String) {
        override fun toString() = text
    }

    private fun value(v: Any?): String = when (v) {
        null -> "null"
        is Boolean, is Int, is Long, is Short, is Byte -> v.toString()
        is Double -> if (v.isFinite()) v.toString() else "null"
        is Float -> if (v.isFinite()) v.toString() else "null"
        is CharSequence, is Enum<*> -> quote(v.toString())
        else -> v.toString().let { if (it.startsWith("{") && it.endsWith("}")) it else quote(it) }
    }

    private fun quote(s: String): String = buildString {
        append('"')
        for (c in s) when {
            c == '"' || c == '\\' -> append('\\').append(c)
            c < ' ' -> append("\\u%04x".format(c.code))
            else -> append(c)
        }
        append('"')
    }
}
