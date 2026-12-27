package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.TimeZone

class LogFileTest {

    @get:Rule
    val tmp = TemporaryFolder()

    private val tokyo = TimeZone.getTimeZone("Asia/Tokyo")

    @Test
    fun formatLine_puts_local_time_level_and_message_on_one_line() {
        // 2026-11-20T04:30:01.234Z is 13:30:01.234 in Tokyo.
        val line = LogFile.formatLine(1_795_149_001_234L, "I", "upload success", tokyo)
        assertEquals("2026-11-20T13:30:01.234+0900 I upload success", line)
    }

    @Test
    fun formatLine_keeps_a_multi_line_message_on_one_line() {
        val line = LogFile.formatLine(0L, "W", "first\nsecond", tokyo)
        assertEquals("1970-01-01T09:00:00.000+0900 W first\\nsecond", line)
    }

    @Test
    fun append_creates_missing_folders_and_keeps_earlier_lines() {
        val file = File(tmp.root, "LOG/link.log")
        val log = LogFile(file, tokyo, clock = { 0L })

        assertTrue(log.append("I", "one"))
        assertTrue(log.append("W", "two"))

        assertEquals(
            listOf(
                "1970-01-01T09:00:00.000+0900 I one",
                "1970-01-01T09:00:00.000+0900 W two",
            ),
            file.readLines(),
        )
    }

    @Test
    fun append_reports_failure_instead_of_throwing() {
        // A regular file where the folder should be makes the write fail.
        val blocker = tmp.newFile("LOG")
        val log = LogFile(File(blocker, "link.log"), tokyo, clock = { 0L })

        assertFalse(log.append("I", "lost"))
    }
}
