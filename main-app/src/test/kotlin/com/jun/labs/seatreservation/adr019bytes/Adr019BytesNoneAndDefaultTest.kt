package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.adr019.P19_NONE
import com.jun.labs.seatreservation.adr019.P19_TTL
import com.jun.labs.seatreservation.domain.SeatStatus
import com.jun.labs.seatreservation.support.IntegrationTest
import com.jun.labs.seatreservation.support.PIN_A_OFF
import com.jun.labs.seatreservation.support.PIN_CLEANUP_OFF
import com.jun.labs.seatreservation.support.PIN_C_OFF
import com.jun.labs.seatreservation.support.PIN_FLYWAY_BASE
import com.jun.labs.seatreservation.support.PIN_INC_OFF
import com.jun.labs.seatreservation.support.PIN_METHOD_NONE
import com.jun.labs.seatreservation.support.PIN_SAFETY_OFF
import com.jun.labs.seatreservation.support.PIN_SHAPE_ONE_SHOT
import org.junit.jupiter.api.Test
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.context.annotation.Import
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** objects 응답(압축 끔)과 같은지 — 상태 · Content-Encoding 유무 · 본문 바이트 */
private fun Adr019BytesBase.assertSameAsObjectsRaw(acceptEncoding: String?, scheduleId: Long, why: String) {
    val expected = objectsRaw(scheduleId, acceptEncoding)
    val actual = getMap(scheduleId, acceptEncoding)
    assertEquals(expected.status, actual.status, "$why — 상태가 objects와 같다: 기대 $expected · 실제 $actual")
    assertEquals(expected.isGzipEncoded, actual.isGzipEncoded, "$why — Content-Encoding이 objects와 같다: 기대 $expected · 실제 $actual")
    assertSameBytes(expected.body, actual.body, why)
}

/*
 * §1 — none × bytes는 담을 캐시가 없어 효과가 없다: 응답 · 지표가 objects와 같다(기동은 된다).
 * 응답 압축 끔 컨텍스트에서 같은 압축 끔 objects 기준 앱과 대조한다 — Accept-Encoding: gzip을 보내도 objects처럼 압축 없이 답한다.
 * 담는 형태(bytes-encoding)가 gzip(기본)이든 identity든 같다.
 */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_NONE, F_BYTES, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesNoneTest : Adr019BytesNoneBase()

/** none × bytes × identity를 담음 × 응답 압축 끔 — 효과 없음(§1). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_NONE, F_BYTES, E_IDENTITY, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesNoneIdentityTest : Adr019BytesNoneBase()

abstract class Adr019BytesNoneBase : Adr019BytesBase() {

    @Test
    fun `§1 none × bytes — 응답이 objects와 같다(gzip 요청 · plain 요청 · 404 · 0석) · 지표는 매번 db · cache 0 · mode none`() {
        assertSameAsObjectsRaw(ACCEPT_GZIP, s, "0석 gzip")
        assertSameAsObjectsRaw(null, s, "0석 plain")
        repeat(30) { i -> if (i % 3 == 1) seat(SeatStatus.HELD) else seat() }
        val db0 = requests("db")
        val c0 = requests("cache")
        repeat(2) { i ->
            assertSameAsObjectsRaw(ACCEPT_GZIP, s, "gzip ${i + 1}")
            assertSameAsObjectsRaw(null, s, "plain ${i + 1}")
        }
        assertEquals(db0 + 4, requests("db"), "none은 GET마다 DB(source=db) — objects와 같은 지표")
        assertEquals(c0, requests("cache"), "none은 캐시에서 답하지 않는다")
        assertEquals(setOf("none"), requestModeTags().map { it.lowercase() }.toSet())
        assertSameAsObjectsRaw(ACCEPT_GZIP, noSuchSchedule, "404 gzip")
        assertSameAsObjectsRaw(null, noSuchSchedule, "404 plain")
    }

    @Test
    fun `§1 none × bytes — 앱 밖 쓰기도 다음 GET에 바로 보인다(캐시 없음 그대로)`() {
        val a = seat()
        assertSameAsObjectsRaw(ACCEPT_GZIP, s, "쓰기 전")
        val before = objectsBody()
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a)
        assertFalse(before.contentEquals(objectsBody()), "자기 점검 — 바뀌었다")
        assertSameAsObjectsRaw(ACCEPT_GZIP, s, "쓰기 뒤 gzip")
        assertSameAsObjectsRaw(null, s, "쓰기 뒤 plain")
    }
}

/*
 * §1 `seat.seat-map.cache-form`을 주지 않은 ttl 컨텍스트(응답 압축 끔)는 1단계 그대로 objects — 'test' 프로필의 objects(코드 · application.yml 기본은 bytes — 기본값 교체 2026-12-03):
 * Accept-Encoding: gzip을 보내도 앱이 gzip 바이트를 내지 않고(압축 끔이라 서블릿 컨테이너도 압축하지 않음) objects 응답과 같은 바이트.
 */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_TTL, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesDefaultObjectsTest : Adr019BytesBase() {

    @Test
    fun `§1 기본 objects — 키 없음은 objects(gzip 요청에도 압축 없는 objects 바이트 · 캐시는 1단계 그대로)`() {
        // '기본'은 이제 'test' 프로필 값이다 — 키 없음은 application-test.yml의 cache-form: objects를 본다(코드 · application.yml 기본 bytes가 아님 · 기본값 교체 2026-12-03 재합의 5)
        repeat(30) { seat() }
        val db0 = requests("db")
        val c0 = requests("cache")
        assertSameAsObjectsRaw(ACCEPT_GZIP, s, "기본 1(db)")
        assertSameAsObjectsRaw(ACCEPT_GZIP, s, "기본 2(cache)")
        assertSameAsObjectsRaw(null, s, "기본 3(cache)")
        assertEquals(db0 + 1, requests("db"))
        assertEquals(c0 + 2, requests("cache"))
        val r = getMap(s, ACCEPT_GZIP)
        assertFalse(r.isGzipEncoded, "기본(objects) · 압축 끔 → gzip 아님: $r")
        assertTrue(r.body.isNotEmpty())
    }
}
