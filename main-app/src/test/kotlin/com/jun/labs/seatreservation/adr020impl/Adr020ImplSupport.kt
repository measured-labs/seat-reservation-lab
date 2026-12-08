package com.jun.labs.seatreservation.adr020impl

import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.assertTrue

// ADR-020 구현 시험 공용(구현 워커 몫 — 블라인드 시험은 adr020/). 키 · 값 · 지표 이름은 명세 §10 '인터페이스 고정'.
const val TIMING_SINGLE_FLIGHT = "seat.seat-map.rebuild.timing=single-flight"

const val M_REBUILDS = "seat.seatmap.rebuilds"
const val M_REBUILD_DURATION = "seat.seatmap.rebuild.duration"
const val M_JOINED = "seat.seatmap.rebuild.joined"
const val M_STALE = "seat.seatmap.stale"
const val M_FAILURES = "seat.seatmap.rebuild.failures"

/**
 * [SeatMapTestHooks.afterDbRead]를 건다 — 회차 [scheduleId]의 재생성마다 수를 세고, 첫 번째 재생성은 [release]가 열릴 때까지 멈춘다([firstRead]가 열린다).
 * [onFirst]는 멈춤이 풀린 뒤 첫 재생성 스레드에서 돈다(실패 주입).
 */
class BlockFirstRead(private val scheduleId: Long, private val onFirst: () -> Unit = {}) {
    val reads = AtomicInteger()
    val firstRead = CountDownLatch(1)
    val release = CountDownLatch(1)

    fun install() {
        SeatMapTestHooks.afterDbRead = { id ->
            if (id == scheduleId && reads.incrementAndGet() == 1) {
                firstRead.countDown()
                release.await(30, TimeUnit.SECONDS)
                onFirst()
            }
        }
    }

    fun awaitFirstRead() = assertTrue(firstRead.await(30, TimeUnit.SECONDS), "첫 재생성이 DB를 읽고 멈춘다")
}

/** 따로 도는 요청 하나 — 결과나 예외를 담는다 */
class Request<T>(name: String, block: () -> T) {
    @Volatile var result: T? = null
    @Volatile var failure: Throwable? = null
    val thread = Thread({
        try {
            result = block()
        } catch (e: Throwable) {
            failure = e
        }
    }, name).apply { isDaemon = true; start() }

    fun join(): Request<T> = apply {
        thread.join(30_000)
        assertTrue(!thread.isAlive, "${thread.name} 요청이 30초 안에 끝나야 한다(끝없이 기다리지 않는다)")
    }
}

/** 요청 스레드들이 모두 기다림(WAITING — 재생성 결과를 기다리며 멈춤)에 들 때까지 */
fun awaitParked(requests: List<Request<*>>, why: String) {
    val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(30)
    while (requests.any { it.thread.state != Thread.State.WAITING }) {
        assertTrue(System.nanoTime() < until, "$why — 상태: ${requests.map { it.thread.state }}")
        Thread.sleep(10)
    }
}
