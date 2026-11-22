package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.adr019.M19_AGE
import com.jun.labs.seatreservation.adr019.SeatMapHooks
import org.junit.jupiter.api.Test
import java.time.Duration
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.test.assertEquals
import kotlin.test.assertFalse

/*
 * test-contract-bytes §3 TTL(ttl · redis) — 앱 Clock 기준 · 읽기 시작 시각부터. bytes 캐시가 담은 바이트 = 맵을 DB에서 읽은 그 순간의 응답 바이트(§1):
 * TTL 안의 캐시 응답은 그때의 objects 바이트(낡은 값), TTL이 지나면 지금 DB의 objects 바이트. 두 형태(gzip · plain) 모두.
 * 쓰기는 JDBC로 직접(앱 경로 밖) — ttl · redis는 쓰기 경로 무효화에 기대지 않는다(1단계 설계-4).
 */
abstract class Adr019BytesTtlCacheBase : Adr019BytesHttpContractBase() {

    abstract val ttl: Duration

    @Test
    fun `§3 TTL — TTL 안은 읽은 순간의 바이트(낡은 값 · 두 형태) · TTL이 지나면 지금 DB 바이트 · 화면 나이는 objects와 같은 규칙`() {
        val a = seat()
        seat()
        val o1 = objectsBody(why = "쓰기 전")
        val db0 = requests("db")
        val c0 = requests("cache")
        val age0 = ageStat()

        assertGet(false, "첫 GET(db)", expected = o1)
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a) // 앱 밖 쓰기
        val o2 = objectsBody(why = "쓰기 뒤")
        assertFalse(o1.contentEquals(o2), "자기 점검 — 쓰기 뒤 objects 응답이 바뀐다")

        val half = ttl.dividedBy(2)
        clock.advance(half)
        assertGet(true, "TTL 안 gzip", expected = o1)
        assertGet(false, "TTL 안 plain", expected = o1)
        assertEquals(c0 + 2, requests("cache"), "TTL 안은 캐시(source=cache)")

        clock.advance(ttl) // 읽은 시각에서 1.5 TTL
        assertGet(true, "TTL 뒤 gzip", expected = o2)
        assertGet(false, "TTL 뒤 plain", expected = o2)
        assertEquals(db0 + 2, requests("db"), "TTL 뒤 첫 GET은 DB(source=db) · 그다음은 새 캐시")
        assertEquals(c0 + 3, requests("cache"))

        val age = ageStat()
        assertEquals(age0.count + 5, age.count, "$M19_AGE — 응답마다 1")
        assertEquals(
            (half.toMillis() * 2).toDouble(), age.totalMillis - age0.totalMillis, 1.0,
            "화면 나이 합 = 0(db) + TTL/2 × 2(캐시) + 0(db) + 0(새 캐시 · 같은 시각) — 고정 시계 기준(1단계 §3과 같은 규칙)",
        )
    }

    @Test
    fun `§3 TTL 경계 — TTL − 1ms는 캐시(옛 바이트) · TTL + 1ms는 DB(새 바이트) · 두 형태`() {
        val a = seat()
        val o1 = objectsBody()
        assertGet(true, "적재(gzip)", expected = o1)
        jdbcTemplate.update("UPDATE product_seat SET status = 'RESERVED' WHERE id = ?", a)
        val o2 = objectsBody()
        clock.advance(ttl.minusMillis(1))
        val c0 = requests("cache")
        assertGet(false, "TTL − 1ms plain", expected = o1)
        assertGet(true, "TTL − 1ms gzip", expected = o1)
        assertEquals(c0 + 2, requests("cache"), "TTL 직전은 캐시")
        clock.advance(Duration.ofMillis(2))
        val db0 = requests("db")
        assertGet(true, "TTL + 1ms gzip", expected = o2)
        assertEquals(db0 + 1, requests("db"), "TTL을 넘긴 캐시는 내지 않는다(DB)")
        assertGet(false, "TTL + 1ms plain", expected = o2)
    }

    @Test
    fun `§3 TTL은 읽기 시작 시각부터 — DB 읽기 뒤 · 적재 전(afterDbRead)에 시계가 흘러도 TTL은 읽기 시작에서 잰다`() {
        val a = seat()
        val o1 = objectsBody()
        val half = ttl.dividedBy(2)
        val once = AtomicBoolean(false)
        SeatMapHooks.afterDbRead { id -> if (id == s && once.compareAndSet(false, true)) clock.advance(half) }
        try {
            assertGet(false, "적재(읽기 시작 t0 · 적재 t0 + TTL/2)", expected = o1)
        } finally {
            SeatMapHooks.afterDbRead(null)
        }
        assertEquals(true, once.get(), "캐시 미스 조회가 afterDbRead 훅을 불렀다(§3 — objects와 같은 자리)")
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a)
        val o2 = objectsBody()

        clock.advance(half.minusMillis(1)) // t0 + TTL − 1ms
        val c0 = requests("cache")
        assertGet(true, "t0 + TTL − 1ms", expected = o1)
        assertEquals(c0 + 1, requests("cache"), "읽기 시작부터 TTL 안 = 캐시")
        clock.advance(Duration.ofMillis(2)) // t0 + TTL + 1ms (적재 시각부터는 TTL/2 + 1ms)
        val db0 = requests("db")
        assertGet(true, "t0 + TTL + 1ms", expected = o2)
        assertEquals(db0 + 1, requests("db"), "TTL은 적재 시각이 아니라 읽기 시작 시각부터 잰다(§3)")
    }

    @Test
    fun `§3 — 회차마다 따로 캐시(다른 회차의 GET이 이 회차의 바이트를 쓰지 않는다)`() {
        seat()
        val other = productScheduleRepository.save(
            com.jun.labs.seatreservation.domain.ProductSchedule(productId = schedule.productId, startsAt = schedule.startsAt),
        )
        productSeatRepository.save(
            com.jun.labs.seatreservation.domain.ProductSeat(scheduleId = other.id!!, section = "B", rowNo = 2, seatNo = 7),
        )
        val o1 = objectsBody(s)
        val o2 = objectsBody(other.id!!)
        assertGet(true, "회차 1", s, o1)
        assertGet(true, "회차 2", other.id!!, o2)
        assertGet(false, "회차 1 다시", s, o1)
        assertGet(false, "회차 2 다시", other.id!!, o2)
    }
}
