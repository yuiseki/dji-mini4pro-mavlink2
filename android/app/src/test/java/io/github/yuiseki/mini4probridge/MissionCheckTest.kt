package io.github.yuiseki.mini4probridge

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

/** missions/bridge.kmz was written by mini4pro-mavlink: 4 points at 20 m, 2 m/s, 3 photos, up to 20 m away. */
class MissionCheckTest {
    private val home = 35.3606 to 138.7274
    private val limits = Preset.MISSIONS.mission!!
    private val good = file().let { zip ->
        generateSequence { zip.nextEntry }.first { it.name == "wpmz/waylines.wpml" }
        zip.readBytes().toString(Charsets.UTF_8)
    }

    private fun file() = ZipInputStream(javaClass.getResourceAsStream("/missions/bridge.kmz")!!)

    private fun check(text: String, limits: MissionLimits = this.limits, home: Pair<Double, Double>? = this.home, back: Int? = 60, name: String = "wpmz/waylines.wpml"): String? {
        val out = ByteArrayOutputStream()
        ZipOutputStream(out).use { it.putNextEntry(ZipEntry(name)); it.write(text.toByteArray()) }
        return MissionCheck.refuse(out.toByteArray().inputStream(), limits, home, back)
    }

    private fun changed(from: String, to: String): String? {
        assertTrue("$from is not in the file", from in good)
        return check(good.replaceFirst(from, to))
    }

    @Test
    fun theBridgesSmallPlanMayFly() = assertNull(check(good))

    @Test
    fun eachLimitHolds() {
        assertNotNull(check(good, limits.copy(points = 3)))
        assertNotNull(check(good, limits.copy(height = 19.0)))
        assertNotNull(check(good, limits.copy(lowest = 21.0)))
        assertNotNull(check(good, limits.copy(speed = 1.9)))
        assertNotNull(check(good, limits.copy(radius = 15.0)))
        assertNotNull(check(good, home = home.first + 0.001 to home.second))
    }

    @Test
    fun onePointOutOfLineIsEnough() {
        val last = good.lastIndexOf("<wpml:executeHeight>20<")
        assertNotNull(check(good.substring(0, last) + good.substring(last).replaceFirst(">20<", ">80<")))
        assertNotNull(changed("<wpml:executeHeight>20<", "<wpml:executeHeight>NaN<"))
        assertNotNull(changed("<wpml:waypointSpeed>2<", "<wpml:waypointSpeed>9<"))
        assertNotNull(changed("<wpml:waypointSpeed>2</wpml:waypointSpeed>", ""))
        assertNotNull(changed("<wpml:globalTransitionalSpeed>2<", "<wpml:globalTransitionalSpeed>15<"))
    }

    @Test
    fun itComesHomeWhenTheRemoteIsLost() {
        assertNotNull(changed("executeLostAction", "goContinue"))
        assertNotNull(changed(">goBack<", ">hover<"))
        assertNotNull(changed("<wpml:executeRCLostAction>goBack</wpml:executeRCLostAction>", ""))
    }

    @Test
    fun whatIsNotKnownIsRefused() {
        assertNotNull(changed("relativeToStartPoint", "WGS84"))
        assertNotNull(changed(">takePhoto<", ">startRecord<"))
        assertNotNull(changed(">noAction<", ">autoLand<"))
        assertNotNull(changed("</Folder>", "</Folder><Folder></Folder>"))
        assertNotNull(changed("<kml", "<!DOCTYPE kml><kml"))
        assertNotNull(check("nonsense"))
        assertEquals("no waylines in the file", check(good, name = "wpmz/template.kml"))
        assertNotNull(MissionCheck.refuse("nonsense".byteInputStream(), limits, home, 60))
    }

    @Test
    fun theWayHomeHasToBeSet() {
        assertNotNull(check(good, home = null))
        assertNotNull(check(good, back = null))
        assertNotNull(check(good, back = 100))
        assertNotNull(check(good, back = 20))
    }

    @Test
    fun onlyTwoPresetsHaveMissions() = assertEquals(listOf(Preset.MISSIONS, Preset.SURVEY), Preset.values().filter { it.mission != null })

    /** missions/survey.kmz was written by the bridge too: 98 photos from 50 m, up to 132 m away, 4 m/s, home at the end. */
    @Test
    fun theBridgesSurveyNeedsTheSurveyPreset() {
        fun refused(p: Preset) = MissionCheck.refuse(javaClass.getResourceAsStream("/missions/survey.kmz")!!, p.mission!!, home, 60)
        assertNull(refused(Preset.SURVEY))
        assertNotNull(refused(Preset.MISSIONS))
    }

    /** The small preset stays as small as it was. */
    @Test
    fun theSmallPresetIsSmall() = assertEquals(MissionLimits(lowest = 5.0, height = 25.0, radius = 25.0, speed = 3.0, points = 30), Preset.MISSIONS.mission)

    /** A survey keeps 30 m from what is on the ground by its height, so a low plan is not one. */
    @Test
    fun aSurveyIsHigh() {
        val survey = Preset.SURVEY.mission!!
        fun at(height: Int) = check(good.replace("<wpml:executeHeight>20<", "<wpml:executeHeight>$height<"), survey)
        assertNotNull(check(good, survey))
        assertNotNull(at(39))
        assertNull(at(50))
        assertNotNull(at(56))
        assertTrue(survey.height < Monitor.HOME_HEIGHT)
        // By hand and by velocities it may go no farther than with the other presets.
        assertEquals(Preset.FLY.limits, Preset.SURVEY.limits)
    }
}
