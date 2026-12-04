package com.jun.labs.seatreservation.adr020impl

import com.fasterxml.jackson.databind.ObjectMapper
import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.SeatMapImplBase
import com.jun.labs.seatreservation.service.RebuildBuild
import com.jun.labs.seatreservation.service.RebuildTiming
import com.jun.labs.seatreservation.service.SeatMapCacheForm
import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import com.jun.labs.seatreservation.service.impl.expiry.SeatMapQuery
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapRedis
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import io.micrometer.core.instrument.simple.SimpleMeterRegistry
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.test.context.TestPropertySource
import java.time.Clock
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlin.random.Random
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * ADR-020 patch(명세 R5 · ADR 설계-4) 구현 시험 — 뷰를 따로 만들어(각자 지표 레지스트리 · background면 각자 스케줄러) 쓰기는 DB를 직접 바꾸고
 * 커밋 뒤 신호를 흉내 내 [SeatMapView.invalidate](좌석 id)를 직접 부른다. 경합 순서는 afterDbRead 훅에서 재생성을 멈춰 만든다.
 * '전체 읽기' 기준 = 같은 ObjectMapper로 [SeatMapView.readDb]를 쓴 바이트.
 */
@TestPropertySource(properties = [MAP_EVENT])
class SeatMapPatchTest : SeatMapImplBase() {
    @Autowired lateinit var query: SeatMapQuery
    @Autowired lateinit var redis: SeatMapRedis
    @Autowired lateinit var mapper: ObjectMapper

    private fun view(timing: RebuildTiming, form: SeatMapCacheForm, registry: SimpleMeterRegistry, build: RebuildBuild = RebuildBuild.PATCH) = SeatMapView(
        query,
        SeatMapProperties(mode = SeatMapMode.EVENT, cacheForm = form, rebuild = SeatMapProperties.Rebuild(timing = timing, build = build)),
        Clock.systemUTC(), registry, redis, mapper,
    )

    /** 뷰가 내는 맵의 JSON 바이트(bytes면 담은 본문을 푼 것 · objects면 같은 ObjectMapper로 쓴 것) */
    private fun SeatMapView.json(): ByteArray = if (servesBytes) body(s).json() else mapper.writeValueAsBytes(seats(s))
    private fun SeatMapView.fullRead(): ByteArray = mapper.writeValueAsBytes(readDb(s))
    private fun SimpleMeterRegistry.rebuilds(build: String) = find(M_REBUILDS).tag("build", build).counter()?.count() ?: 0.0
    private fun setStatus(seatId: Long, status: String) = jdbcTemplate.update("UPDATE product_seat SET status = ? WHERE id = ?", status, seatId)

    /** 쓰기(커밋) 뒤 신호 — 앱의 SeatMapChanges.deliver와 같은 순서 */
    private fun write(v: SeatMapView, seatId: Long, status: String) {
        setStatus(seatId, status)
        v.invalidate(s, listOf(seatId))
    }

    private fun assertMatchesFullRead(v: SeatMapView, why: String) = assertContentEquals(v.fullRead(), v.json(), "$why — patch 맵이 전체 읽기와 다르다")

    /**
     * 안정될 때까지 기다린다 — 조회가 낡은 맵을 내지 않았고(background: `seat.seatmap.stale`이 그 조회에서 오르지 않음 = 담긴 맵의 세대가 지금 세대 —
     * 남은 재생성이 없고 그 맵을 담은 재생성은 이미 셌다 · single-flight는 늘 지금 세대) 그 맵이 전체 읽기와 같을 때. 바이트가 같다는 것만으로는 안정이 아니다:
     * 마지막 쓰기가 같은 값을 다시 쓴 것이면 바이트는 같아도 그 신호의 재생성이 아직 예약 · 진행 중일 수 있다(그 뒤 지표 · 맵이 바뀐다).
     */
    private fun awaitSettled(v: SeatMapView, registry: SimpleMeterRegistry, why: String) {
        val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(10)
        while (true) {
            val stale = registry.stale()
            val served = v.json()
            if (registry.stale() == stale && served.contentEquals(v.fullRead())) return
            if (System.nanoTime() > until) {
                assertMatchesFullRead(v, why)
                throw AssertionError("$why — 10초 안에 낡지 않은 맵이 되지 않았다(맵은 전체 읽기와 같지만 세대가 낡았다)")
            }
            Thread.sleep(20)
        }
    }
    private fun SimpleMeterRegistry.stale() = find(M_STALE).counter()?.count() ?: 0.0

    private fun awaitMatchesFullRead(v: SeatMapView, why: String) {
        val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(10)
        while (!v.json().contentEquals(v.fullRead())) {
            if (System.nanoTime() > until) assertMatchesFullRead(v, why)
            Thread.sleep(20)
        }
    }

    // ── 가정 2(명세 §8) — 임의 쓰기 순서 뒤 안정된 patch 맵 = 전체 읽기(바이트 단위) ──

    private fun stableAfterRandomWrites(timing: RebuildTiming, form: SeatMapCacheForm, rounds: Int) {
        val ids = seats(40).toMutableList()
        val nextSeatNo = AtomicInteger(1_000)
        var patches = 0.0
        var fulls = 0.0
        repeat(rounds) { round ->
            val seed = round * 7919 + timing.ordinal * 31 + form.ordinal
            val registry = SimpleMeterRegistry()
            val v = view(timing, form, registry)
            val writing = AtomicBoolean(true)
            /** 재생성 도중 쓰기 훅 안에 있는 수 — [writing]을 보기 전에 올린다(내린 뒤 0이면 그 뒤 훅은 모두 writing=false를 본다) */
            val inHook = AtomicInteger()
            val pool = Executors.newFixedThreadPool(5)
            try {
                v.json() // 기준 맵(전체 읽기)
                val inRebuild = Random(seed)
                // 재생성 도중 쓰기 — DB를 읽은 뒤 · 담기 전에 다른 좌석(때로 같은 좌석)을 바꾸고 신호한다
                SeatMapTestHooks.afterDbRead = { id ->
                    if (id == s) {
                        inHook.incrementAndGet()
                        try {
                            if (writing.get()) {
                                val pick = synchronized(ids) { if (inRebuild.nextInt(3) == 0) ids[inRebuild.nextInt(ids.size)] to inRebuild.nextInt(3) else null }
                                pick?.let { (seat, st) -> write(v, seat, listOf("AVAILABLE", "HELD", "RESERVED")[st]) }
                            }
                        } finally {
                            inHook.decrementAndGet()
                        }
                    }
                }
                val readers = (0 until 2).map { pool.submit { while (writing.get()) v.json() } }
                val writers = (0 until 3).map { w ->
                    pool.submit {
                        val rnd = Random(seed * 13 + w)
                        repeat(20) {
                            when (rnd.nextInt(20)) {
                                0 -> if (round % 2 == 0) { // 맵에 없는 좌석(새 좌석 — 짝수 회차만: 홀수 회차는 patch 사슬이 전체 읽기로 끊기지 않게) — 다음 재생성은 전체 읽기
                                    val created = createSeat(nextSeatNo.incrementAndGet()).id!!
                                    synchronized(ids) { ids += created }
                                    v.invalidate(s, listOf(created))
                                } else {
                                    write(v, synchronized(ids) { ids[rnd.nextInt(ids.size)] }, "RESERVED")
                                }
                                1 -> { // 한 커밋에 여러 좌석
                                    val two = synchronized(ids) { listOf(ids[rnd.nextInt(ids.size)], ids[rnd.nextInt(ids.size)]) }
                                    two.forEach { setStatus(it, "HELD") }
                                    v.invalidate(s, two)
                                }
                                else -> write(v, synchronized(ids) { ids[rnd.nextInt(ids.size)] }, listOf("AVAILABLE", "HELD", "RESERVED")[rnd.nextInt(3)])
                            }
                            if (rnd.nextInt(4) == 0) Thread.sleep(rnd.nextLong(3))
                        }
                    }
                }
                writers.forEach { it.get(60, TimeUnit.SECONDS) }
                writing.set(false)
                readers.forEach { it.get(60, TimeUnit.SECONDS) }
                // writing=true를 이미 본 훅(background면 스케줄러 스레드)의 쓰기가 끝나기 전에 안정을 판정하면, 판정 뒤 그 쓰기가 맵을 다시 낡게 한다
                val hooksUntil = System.nanoTime() + TimeUnit.SECONDS.toNanos(10)
                while (inHook.get() > 0) {
                    check(System.nanoTime() < hooksUntil) { "가정 2 round $round — 재생성 도중 쓰기 훅이 10초 안에 끝나지 않았다" }
                    Thread.sleep(5)
                }
                SeatMapTestHooks.afterDbRead = null
                awaitSettled(v, registry, "가정 2 round $round seed $seed ($timing · $form)")
                assertMatchesFullRead(v, "가정 2 round $round — 다시 읽어도 같다")
                // 안정된 맵을 기준으로 한 번 더 patch — 사슬의 끝이 맞다
                val p = registry.rebuilds("patch")
                write(v, ids[round % ids.size], "HELD")
                awaitSettled(v, registry, "가정 2 round $round — 안정 뒤 한 번 더 쓰기")
                assertEquals(p + 1, registry.rebuilds("patch"), "안정 뒤 쓰기 하나는 patch 하나")
                patches += registry.rebuilds("patch")
                fulls += registry.rebuilds("full")
            } finally {
                writing.set(false)
                SeatMapTestHooks.afterDbRead = null
                pool.shutdownNow()
                v.shutdown()
            }
        }
        println("ADR-020 가정 2($timing · $form): $rounds 회 모두 일치 · 재생성 patch ${patches.toLong()} · full ${fulls.toLong()}")
        assertTrue(patches >= rounds, "patch 재생성이 실제로 돌았다(patch ${patches.toLong()} · full ${fulls.toLong()})")
    }

    @Test
    fun `가정 2 — single-flight · bytes(gzip) — 무작위 동시 쓰기 · 재생성 도중 쓰기 30회 뒤 안정된 patch 맵은 전체 읽기와 바이트 단위로 같다`() =
        stableAfterRandomWrites(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, 30)

    @Test
    fun `가정 2 — single-flight · objects — 무작위 쓰기 30회 뒤 안정된 patch 맵은 전체 읽기와 같다`() =
        stableAfterRandomWrites(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.OBJECTS, 30)

    @Test
    fun `가정 2 — background(W 0) · bytes(gzip) — 무작위 쓰기 30회 뒤 안정된 patch 맵은 전체 읽기와 바이트 단위로 같다`() =
        stableAfterRandomWrites(RebuildTiming.BACKGROUND, SeatMapCacheForm.BYTES, 30)

    // ── 목록 되돌림 · 원자적 가져가기 ──

    @Test
    fun `되돌림(미적재) — 재생성 중 신호로 결과를 담지 못하면 가져간 좌석을 되돌려 다음 patch가 함께 고친다`() {
        val (a, b) = seats(2)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, registry)
        v.json()
        write(v, a, "HELD")
        val hook = BlockFirstRead(s).also { it.install() }
        val first = Request("patch-a") { v.json() }
        hook.awaitFirstRead() // a를 가져가 다시 읽은 뒤 멈춤
        write(v, b, "HELD") // 세대가 바뀐다 → 첫 재생성은 담지 못한다
        hook.release.countDown()
        first.join()
        assertNull(first.failure)
        SeatMapTestHooks.afterDbRead = null
        assertMatchesFullRead(v, "a(되돌린 좌석) · b(새 신호) 모두 고쳐진다")
        assertEquals(2.0, registry.rebuilds("patch"), "두 재생성 모두 patch")
        assertEquals(1.0, registry.rebuilds("full"), "처음 한 번만 전체 읽기")
    }

    @Test
    fun `되돌림(실패) — patch 재생성이 실패하면 가져간 좌석을 되돌려 다음 재생성이 고친다`() {
        val (a) = seats(2)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, registry)
        v.json()
        write(v, a, "HELD")
        BlockFirstRead(s) { throw IllegalStateException("시험 주입: patch 재생성 실패") }.also { it.install(); it.release.countDown() }
        val failed = Request("patch-fail") { v.json() }.join()
        assertNotNull(failed.failure, "첫 patch 재생성은 실패한다")
        assertEquals(1.0, registry.find(M_FAILURES).counter()!!.count(), "실패 지표")
        assertMatchesFullRead(v, "되돌린 a가 다음 재생성에 고쳐진다")
        assertEquals(2.0, registry.rebuilds("patch"), "실패한 것 + 다음 것 모두 patch")
    }

    @Test
    fun `신호와 재생성 시작 경합(background) — 목록을 가져간 뒤 온 신호는 남은 목록에 있고 담긴 결과 뒤 다음 patch가 고친다`() {
        val (a, b) = seats(2)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.BACKGROUND, SeatMapCacheForm.BYTES, registry)
        try {
            v.json()
            val hook = BlockFirstRead(s).also { it.install() }
            write(v, a, "HELD") // 스케줄러가 a를 가져가 다시 읽고 멈춘다
            hook.awaitFirstRead()
            write(v, b, "RESERVED") // 가져간 뒤 신호 — background는 앞 결과를 담고(가져간 a 소비) b를 다시 예약한다
            hook.release.countDown()
            awaitMatchesFullRead(v, "a · b 모두 담긴다")
            assertTrue(registry.rebuilds("patch") >= 2.0, "두 재생성 모두 patch(${registry.rebuilds("patch")})")
            assertEquals(1.0, registry.rebuilds("full"), "처음 한 번만 전체 읽기")
        } finally {
            v.shutdown()
        }
    }

    // ── 전체 읽기로 돌아가는 경우 ──

    @Test
    fun `맵에 없는 좌석의 신호 — 다음 재생성은 전체 읽기이고 그 좌석이 맵에 들어간다`() {
        val (a) = seats(1)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, registry)
        v.json()
        write(v, a, "HELD")
        assertMatchesFullRead(v, "맵에 있는 좌석")
        assertEquals(1.0, registry.rebuilds("patch"))
        val extra = createSeat(99).id!!
        v.invalidate(s, listOf(extra))
        assertMatchesFullRead(v, "새 좌석 신호 뒤")
        assertEquals(2.0, registry.rebuilds("full"), "새 좌석 → 전체 읽기")
        assertEquals(1.0, registry.rebuilds("patch"), "그 재생성은 patch가 아니다")
    }

    @Test
    fun `맵에서 사라진 좌석 — 그 회차에서 다시 읽히지 않으면 patch 맵에서 빠진다(전체 읽기와 같게)`() {
        val (a, b) = seats(2)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.OBJECTS, registry)
        v.json()
        jdbcTemplate.update("DELETE FROM product_seat WHERE id = ?", a)
        write(v, b, "HELD")
        v.invalidate(s, listOf(a))
        assertMatchesFullRead(v, "지운 좌석 신호 뒤")
        assertEquals(1.0, registry.rebuilds("patch"), "patch로 고쳤다")
    }

    @Test
    fun `신호 전달 실패 — 그 뒤 첫 재생성은 전체 읽기 · 재생성 도중의 실패도 다음 재생성을 전체 읽기로 만든다`() {
        val (a, b) = seats(2)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, registry)
        v.json()
        write(v, a, "HELD")
        v.json()
        assertEquals(1.0, registry.rebuilds("patch"), "전제 — patch")
        // 신호를 놓쳤다(DB는 바뀌었는데 무효화 없음) + 실패 알림
        setStatus(b, "HELD")
        v.signalFailed()
        write(v, a, "AVAILABLE")
        assertMatchesFullRead(v, "신호 실패 뒤 — 놓친 b도 보인다")
        assertEquals(2.0, registry.rebuilds("full"), "신호 실패 → 전체 읽기")
        // 재생성(시작 뒤) 도중 실패 알림 — 그 재생성은 담기지만 다음은 전체 읽기
        write(v, a, "HELD")
        val hook = BlockFirstRead(s).also { it.install() }
        val r = Request("patch-during-failure") { v.json() }
        hook.awaitFirstRead()
        setStatus(b, "AVAILABLE") // 놓친 신호
        v.signalFailed()
        hook.release.countDown()
        r.join()
        assertNull(r.failure)
        SeatMapTestHooks.afterDbRead = null
        assertEquals(2.0, registry.rebuilds("patch"), "실패 알림 전에 시작한 재생성은 patch")
        write(v, a, "AVAILABLE")
        assertMatchesFullRead(v, "재생성 도중 신호 실패 뒤")
        assertEquals(3.0, registry.rebuilds("full"), "재생성 도중 실패 알림 → 다음은 전체 읽기")
    }

    @Test
    fun `좌석을 모르는 무효화 — 다음 재생성은 전체 읽기이고 그 재생성이 실패해도 표시가 남는다`() {
        val (a, b) = seats(2)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, registry)
        v.json()
        setStatus(b, "HELD")
        v.invalidate(s) // 좌석 모름
        BlockFirstRead(s) { throw IllegalStateException("시험 주입: 전체 읽기 실패") }.also { it.install(); it.release.countDown() }
        assertNotNull(Request("full-fail") { v.json() }.join().failure)
        SeatMapTestHooks.afterDbRead = null
        assertEquals(2.0, registry.rebuilds("full"), "좌석 모름 → 전체 읽기(실패)")
        write(v, a, "HELD")
        assertMatchesFullRead(v, "실패 뒤에도 b가 보인다")
        assertEquals(3.0, registry.rebuilds("full"), "실패한 전체 읽기 뒤 다음도 전체 읽기")
        assertEquals(0.0, registry.rebuilds("patch"))
    }

    @Test
    fun `전체 비움 뒤 — 다음 재생성은 전체 읽기다`() {
        val (a) = seats(1)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.BACKGROUND, SeatMapCacheForm.BYTES, registry)
        try {
            v.json()
            val p0 = registry.rebuilds("patch")
            write(v, a, "HELD")
            awaitMatchesFullRead(v, "쓰기 뒤")
            assertEquals(p0 + 1, registry.rebuilds("patch"), "전제 — patch")
            val full = registry.rebuilds("full")
            v.clearAll()
            write(v, a, "AVAILABLE")
            assertMatchesFullRead(v, "전체 비움 뒤(맵 없음 — 기다린다)")
            assertEquals(full + 1, registry.rebuilds("full"), "전체 비움 뒤 → 전체 읽기")
            assertEquals(p0 + 1, registry.rebuilds("patch"))
        } finally {
            v.shutdown()
        }
    }

    // ── 지표 ──

    @Test
    fun `지표 — patch면 rebuilds · rebuild_duration이 build=patch로 나오고 full 구성에는 build=patch가 없다`() {
        val (a) = seats(1)
        val registry = SimpleMeterRegistry()
        val v = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, registry)
        v.json()
        write(v, a, "HELD")
        v.json()
        assertEquals(1.0, registry.rebuilds("patch"))
        assertEquals(1L, registry.find(M_REBUILD_DURATION).tag("build", "patch").timer()!!.count())
        assertEquals(1L, registry.find(M_REBUILD_DURATION).tag("build", "full").timer()!!.count())
        val fullRegistry = SimpleMeterRegistry()
        val fullView = view(RebuildTiming.SINGLE_FLIGHT, SeatMapCacheForm.BYTES, fullRegistry, RebuildBuild.FULL)
        fullView.json()
        write(fullView, a, "AVAILABLE")
        fullView.json()
        assertNull(fullRegistry.find(M_REBUILDS).tag("build", "patch").counter(), "full 구성은 build=patch 지표를 만들지 않는다")
        assertEquals(2.0, fullRegistry.rebuilds("full"))
    }
}
