package com.jun.labs.seatreservation.adr020

import com.jun.labs.seatreservation.adr019bytesimpl.mixedSeats
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapPush
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import org.junit.jupiter.api.Test
import org.mockito.ArgumentMatchers.anyCollection
import org.mockito.ArgumentMatchers.anyLong
import org.mockito.Mockito.doAnswer
import org.springframework.test.context.TestPropertySource
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean
import java.util.concurrent.ConcurrentLinkedDeque
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlin.random.Random
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * patch(§5 6 · R5) — 조합마다 같은 시험: 임의의 쓰기 순서(동시 쓰기 · 재생성 도중 쓰기) 뒤 쓰기가 멈추고 신호가 모두 전달되면 안정된 patch 맵 = 전체 읽기(바이트 단위 · 풀어서 JSON도).
 * 신호는 선점 · 해제 HTTP의 커밋 뒤(afterCommit — 요청 스레드에서 응답 전) 전달되므로 HTTP가 돌아오면 전달이 끝났다.
 * 전체 읽기로 돌아가는 경우(맵에 없는 좌석 · 전체 비움)는 다음 재생성이 build=full로 세지는지 본다.
 */
abstract class Adr020PatchCases : Adr020Base() {
    override val build = "patch"

    @Test
    fun `R5 (5-6) 동시 쓰기 · 재생성 도중 쓰기 뒤 안정된 patch 맵이 전체 읽기와 바이트 단위로 같다`() {
        val seats = mixedSeats(60)
        val free = seats.filter { it.status.name == "AVAILABLE" }.map { it.id!! }
        val injectSeats = ConcurrentLinkedDeque(free.take(4)) // 재생성 도중 쓰기용
        val writerSeats = free.drop(4)
        mapJson() // 맵을 담는다(전체 읽기)
        val patchBefore = rebuilds("patch")
        val writing = AtomicBoolean(true)
        val injected = AtomicInteger()
        val injector = Executors.newSingleThreadExecutor()
        SeatMapTestHooks.afterDbRead = { id ->
            if (id == s && writing.get()) {
                injectSeats.pollFirst()?.let { seat ->
                    // 재생성 스레드는 DB를 읽은 뒤 · 적재 전에 멈춰 있고, 그동안 다른 스레드의 쓰기가 커밋 · 신호된다
                    runCatching { injector.submit { hold(seat, 9_000 + seat) }.get(10, TimeUnit.SECONDS) }
                        .onSuccess { injected.incrementAndGet() }
                }
            }
        }
        val reader = Thread { while (writing.get()) runCatching { getRaw(gzip = true) } }.apply { isDaemon = true; start() }
        val pool = Executors.newFixedThreadPool(3)
        try {
            val jobs = (0 until 3).map { w ->
                pool.submit {
                    val rnd = Random(w * 31 + 7)
                    val mine = mutableListOf<Pair<Long, Long>>() // holdId to userId
                    repeat(25) { i ->
                        if (mine.isNotEmpty() && rnd.nextInt(3) == 0) {
                            val (h, u) = mine.removeAt(rnd.nextInt(mine.size))
                            releaseHold(h, u)
                        } else {
                            val u = 10_000L + w * 1000 + i
                            val r = holdRaw(writerSeats[rnd.nextInt(writerSeats.size)], u)
                            if (r.status == 201) mine += json(r).get("holdId").asLong() to u
                        }
                    }
                }
            }
            jobs.forEach { it.get(60, TimeUnit.SECONDS) }
        } finally {
            writing.set(false)
            pool.shutdownNow()
            reader.join(10_000)
            injector.shutdownNow()
            SeatMapTestHooks.afterDbRead = null
        }
        assertTrue(injected.get() >= 1, "전제 — 재생성 도중 쓰기가 한 번 이상 끼었다(${injected.get()})")
        val expected = fullReadJson()
        val got = awaitMapEquals(expected, "R5 안정 뒤 일치")
        assertEquals(objectMapper.readTree(expected), objectMapper.readTree(got), "풀어서 본 JSON도 같다")
        assertContentEquals(expected, mapJson(), "안정된 맵(다시 읽어도 같다)")
        assertTrue(rebuilds("patch") - patchBefore >= 1.0, "R5 · R8 — patch 재생성이 실제로 있었다($M_REBUILDS{build=patch})")
    }

    @Test
    fun `R5 (5-6) 맵에 없는 좌석이 신호되면 다음 재생성은 전체 읽기다`() {
        val (a) = seats(2)
        mapJson()
        val p0 = rebuilds("patch") // 쓰기 전에 센다 — background는 무효화 때 곧바로 재생성해 응답 전에 셀 수 있다
        hold(a, 100)
        awaitMapEquals(fullReadJson(), "쓰기 뒤")
        assertTrue(rebuilds("patch") - p0 >= 1.0, "전제 — 맵에 있는 좌석의 쓰기는 patch로 고친다($M_REBUILDS{build=patch})")
        val extra = createSeat(99).id!! // 신호 없는 새 좌석
        val full = rebuilds("full")
        val patch = rebuilds("patch")
        changes.publish(s, listOf(extra)) // 트랜잭션 밖 → 곧바로 전달
        awaitMapEquals(fullReadJson(), "맵에 없는 좌석 신호 뒤")
        assertTrue(rebuilds("full") - full >= 1.0, "R5 — 맵에 없는 좌석 → 전체 읽기($M_REBUILDS{build=full})")
        assertEquals(0.0, rebuilds("patch") - patch, "R5 — 그 재생성은 patch가 아니다")
    }

    @Test
    fun `R5 (5-6) 전체 비움 뒤 다음 재생성은 전체 읽기다`() {
        val (a, b) = seats(2)
        mapJson()
        val p0 = rebuilds("patch") // 쓰기 전에 센다(위와 같은 까닭)
        hold(a, 100)
        awaitMapEquals(fullReadJson(), "쓰기 뒤")
        assertTrue(rebuilds("patch") - p0 >= 1.0, "전제 — patch로 고친다")
        changes.publishAll() // 트랜잭션 밖 → 곧바로 전체 비움
        hold(b, 101)
        val full = rebuilds("full")
        val patch = rebuilds("patch")
        awaitMapEquals(fullReadJson(), "전체 비움 뒤")
        assertTrue(rebuilds("full") - full >= 1.0, "R5 — 전체 비움 뒤 → 전체 읽기($M_REBUILDS{build=full})")
        assertEquals(0.0, rebuilds("patch") - patch, "R5 — 그 재생성은 patch가 아니다")
    }
}

/** single-flight · patch · bytes gzip */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, ENCODING_GZIP, "$TIMING=single-flight", "$BUILD=patch"])
class Adr020SingleFlightPatchTest : Adr020PatchCases()

/** background(W 0) · patch · bytes gzip */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES, ENCODING_GZIP, "$TIMING=background", "$BUILD=patch", "$MIN_INTERVAL=0"])
class Adr020BackgroundPatchTest : Adr020PatchCases() {
    override val background = true
}

/**
 * single-flight · patch · objects(R5 'objects면 목록') + 푸시 켬 — 신호 전달 실패를 만들려고 푸시 전송을 던지게 한다
 * (SeatMapChanges가 전달 예외를 잡아 `seat.seatmap.signal.failures`를 올린다 — R5 '신호 전달이 실패했으면 다음은 전체 읽기').
 */
@TestPropertySource(properties = [MAP_EVENT, FORM_OBJECTS, "seat.seat-map.push.enabled=true", "$TIMING=single-flight", "$BUILD=patch"])
class Adr020ObjectsPatchTest : Adr020PatchCases() {
    override val bytesGzip = false

    @MockitoSpyBean lateinit var push: SeatMapPush

    @Test
    fun `R5 (5-6) 신호 전달이 실패하면(signal_failures 증가) 그 다음 재생성은 전체 읽기다`() {
        val (a, b, c) = seats(3)
        mapJson()
        hold(a, 100)
        val p0 = rebuilds("patch")
        awaitMapEquals(fullReadJson(), "쓰기 뒤")
        assertTrue(rebuilds("patch") - p0 >= 1.0, "전제 — patch로 고친다")
        val failing = s
        doAnswer { inv -> if (inv.getArgument<Long>(0) == failing) throw IllegalStateException("시험 주입: 푸시 전송 실패") else inv.callRealMethod() }
            .`when`(push).changed(anyLong(), anyCollection())
        val signalFailures = counterSum(M_SIGNAL_FAILURES)
        hold(b, 101)
        assertTrue(counterSum(M_SIGNAL_FAILURES) - signalFailures >= 1.0, "전제 — 신호 전달 실패가 $M_SIGNAL_FAILURES 로 셌다")
        doAnswer { it.callRealMethod() }.`when`(push).changed(anyLong(), anyCollection())
        hold(c, 102) // 정상 신호 — 앞 실패 뒤의 첫 재생성을 부른다
        val full = rebuilds("full")
        val patch = rebuilds("patch")
        awaitMapEquals(fullReadJson(), "신호 실패 뒤")
        assertTrue(rebuilds("full") - full >= 1.0, "R5 — 신호 실패 뒤 → 전체 읽기($M_REBUILDS{build=full})")
        assertEquals(0.0, rebuilds("patch") - patch, "R5 — 그 재생성은 patch가 아니다")
    }
}
