package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.adr019.HOLD_TTL
import com.jun.labs.seatreservation.adr019.P19_EVENT
import com.jun.labs.seatreservation.adr019.SeatMapHooks
import com.jun.labs.seatreservation.service.ExpireHoldsUseCase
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
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.context.annotation.Import
import java.time.Duration
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/*
 * test-contract-bytes §3 — event × bytes의 무효화(쓰기 경로 커밋 뒤) · 세대 번호(무효화와 적재의 경합)는 objects와 같다.
 * 캐시는 한 형태(bytes-encoding)를 담고 다른 요청 형태는 그때 변환하므로(재합의 2 Q/A 15), 무효화 뒤에는 **두 요청 형태 모두** 새 바이트여야 한다(어느 형태를 먼저 묻든).
 * 경로마다 먼저 [primeBoth]로 두 요청 형태를 캐시에서 답하게 한다(source=cache 확인) — 무효화가 없으면 옛 바이트가 나와 실패한다.
 */
abstract class Adr019BytesEventContractBase : Adr019BytesHttpContractBase() {

    override val modeValue = "event"

    @Autowired lateinit var expire: ExpireHoldsUseCase

    /** 쓰기 뒤 — objects 기준이 바뀌었는지(자기 점검) 보고, [gzipFirst] 순서로 두 형태 모두 새 바이트인지 본다. */
    private fun assertFreshBoth(old: ByteArray, gzipFirst: Boolean, why: String, changed: Boolean = true): ByteArray {
        val now = objectsBody(why = "$why 기준")
        assertEquals(changed, !old.contentEquals(now), "자기 점검 — $why: objects 응답이 ${if (changed) "바뀌었다" else "그대로다"}")
        assertGet(gzipFirst, "$why — 다음 GET(${if (gzipFirst) "gzip" else "plain"})", expected = now)
        assertGet(!gzipFirst, "$why — 그다음 GET(${if (gzipFirst) "plain" else "gzip"})", expected = now)
        return now
    }

    @Test
    fun `§3 무효화 — 1석 선점 커밋 뒤 두 형태 모두 새 바이트(gzip 먼저) · 거부된 선점(409)은 바꾸지 않는다`() {
        val a = seat()
        seat()
        val o1 = primeBoth()
        holdOk(a, 100)
        val o2 = assertFreshBoth(o1, gzipFirst = true, why = "1석 선점 뒤")

        primeBoth()
        val rejected = holdHttp(a, 200)
        assertEquals(409, rejected.status, "남이 잡은 좌석 선점 → 409: $rejected")
        assertFreshBoth(o2, gzipFirst = false, why = "거부된 선점 뒤", changed = false)
    }

    @Test
    fun `§3 무효화 — 1석 해제 커밋 뒤 두 형태 모두 새 바이트(plain 먼저)`() {
        val a = seat()
        seat()
        val h = holdOk(a, 100)
        val o1 = primeBoth()
        assertEquals(204, releaseHold(h, 100).status, "1석 해제 204")
        assertFreshBoth(o1, gzipFirst = false, why = "1석 해제 뒤")
    }

    @Test
    fun `§3 무효화 — 한 형태만 캐시에서 읽은 뒤 쓰기가 나도 다른 형태가 옛 바이트로 남지 않는다`() {
        val a = seat()
        val o1 = objectsBody()
        assertGet(true, "gzip만 적재", expected = o1)
        assertGet(true, "gzip만 적재(cache)", expected = o1)
        holdOk(a, 100)
        assertFreshBoth(o1, gzipFirst = false, why = "plain을 처음 묻는 GET")
    }

    @Test
    fun `§3 무효화 — 만료 배치가 홀드를 지우면 두 형태 모두 새 바이트`() {
        val a = seat()
        val b = seat()
        holdOk(a, 100)
        holdOk(b, 200)
        val o1 = primeBoth()
        clock.advance(HOLD_TTL.plus(Duration.ofSeconds(1)))
        assertGet(true, "배치 전(저장 HELD 그대로 — sweep)", expected = o1)
        assertEquals(2, expire.expire(), "만료 배치가 두 홀드를 지운다")
        assertFreshBoth(o1, gzipFirst = true, why = "만료 배치 뒤")
    }

    @Test
    fun `§3 세대 번호 — 캐시 미스 조회가 DB를 읽고 멈춘 사이(afterDbRead) 선점이 커밋되면 옛 바이트가 캐시에 남지 않는다(두 형태)`() {
        val a = seat()
        seat()
        val o1 = objectsBody(why = "선점 전")
        val reached = CountDownLatch(1)
        val release = CountDownLatch(1)
        val once = AtomicBoolean(false)
        SeatMapHooks.afterDbRead { id ->
            if (id == s && once.compareAndSet(false, true)) {
                reached.countDown()
                release.await(30, TimeUnit.SECONDS)
            }
        }
        try {
            val slowGet = pool.submit<RawHttp> { getMap(s, gzip = true) }
            assertTrue(reached.await(15, TimeUnit.SECONDS), "캐시 미스 조회가 afterDbRead 훅을 부르지 않았다(§3 — objects와 같은 자리)")

            // 선점은 따로 돌린다 — 무효화가 진행 중 적재를 기다리는 구현이어도 시험이 멈추지 않게(5초 뒤 훅을 푼다 — 1단계 시험과 같은 방식)
            val holding = pool.submit<RawHttp> { rawPost(port, "/api/schedules/$s/seats/$a/hold", 100) }
            runCatching { holding.get(5, TimeUnit.SECONDS) }
            release.countDown()
            val held = holding.get(30, TimeUnit.SECONDS)
            assertEquals(201, held.status, "선점 커밋: $held")

            val old = slowGet.get(30, TimeUnit.SECONDS)
            assertEquals(200, old.status, "멈췄던 조회도 200: $old")
            // §2 규칙(담는 형태 · 응답 압축 조건별 Content-Encoding · 한 겹 · application/json) + 본문 = 그 조회가 DB를 읽은 시점(선점 전)의 objects 응답 o1
            // (S4′ — 멈췄던 조회 자신은 읽은 그 시점의 맵을 낸다. o1과 그 DB 읽기 사이에 쓰기는 없다)
            assertBytesResponse(old, true, o1, "멈췄던 조회는 읽은 시점(선점 전)의 맵을 §2 규칙으로 낸다")
        } finally {
            release.countDown()
            SeatMapHooks.afterDbRead(null)
        }
        val o2 = objectsBody(why = "선점 뒤")
        assertFalse(o1.contentEquals(o2), "자기 점검 — 선점으로 objects 응답이 바뀌었다")
        assertGet(false, "경합 뒤 다음 GET(plain)", expected = o2)
        assertGet(true, "경합 뒤 그다음 GET(gzip)", expected = o2)
        assertGet(false, "경합 뒤 셋째 GET(plain)", expected = o2)
    }
}

/** event × bytes × 응답 압축 켬. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_EVENT, F_BYTES, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesEventCompressionOnTest : Adr019BytesEventContractBase()

/** event × bytes × 응답 압축 끔(명시). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_EVENT, F_BYTES, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesEventCompressionOffTest : Adr019BytesEventContractBase()

/** event × bytes × identity를 담음 × 응답 압축 켬(재합의 2 Q/A 15). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_EVENT, F_BYTES, E_IDENTITY, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesEventIdentityCompressionOnTest : Adr019BytesEventContractBase()

/** event × bytes × identity를 담음 × 응답 압축 끔. */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_EVENT, F_BYTES, E_IDENTITY, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesEventIdentityCompressionOffTest : Adr019BytesEventContractBase()
