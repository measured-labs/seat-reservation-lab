package com.jun.labs.seatreservation.adr019impl

import com.fasterxml.jackson.databind.JsonNode
import com.fasterxml.jackson.databind.ObjectMapper
import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.api.USER_ID_HEADER
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapChanges
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapPush
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import com.jun.labs.seatreservation.support.IntegrationTest
import com.jun.labs.seatreservation.support.PIN_A_OFF
import com.jun.labs.seatreservation.support.PIN_CLEANUP_OFF
import com.jun.labs.seatreservation.support.PIN_C_OFF
import com.jun.labs.seatreservation.support.PIN_FLYWAY_BASE
import com.jun.labs.seatreservation.support.PIN_INC_OFF
import com.jun.labs.seatreservation.support.PIN_METHOD_NONE
import com.jun.labs.seatreservation.support.PIN_SAFETY_OFF
import com.jun.labs.seatreservation.support.PIN_SHAPE_ONE_SHOT
import io.micrometer.core.instrument.MeterRegistry
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.boot.test.web.server.LocalServerPort
import org.springframework.context.annotation.Import
import java.io.BufferedReader
import java.io.InputStream
import java.io.InputStreamReader
import java.net.Socket
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * 상태 푸시(S7 · DV-4) — 실제 서버(RANDOM_PORT) · 소켓으로 SSE를 읽는다. 조회 모드는 'test' 프로필의 none(푸시는 모드와 별개 손잡이).
 * 연결 직후 snapshot(GET과 같은 배열) · 그 뒤 change(바뀐 좌석의 보낼 때 상태) · 구독을 먼저 걸어 첫 맵과 그 사이 변경을 놓치지 않는다 · 끊으면 구독 정리.
 */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        "seat.hold.expiry-scheduler-enabled=false", "seat.compensation.scheduler-enabled=false", PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF,
        PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT, PIN_FLYWAY_BASE, PUSH_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class SeatMapPushTest : IntegrationTest() {
    @LocalServerPort var port: Int = 0
    @Autowired lateinit var meters: MeterRegistry

    private val mapper = ObjectMapper()
    private val http: HttpClient = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build()
    private val s: Long get() = schedule.id!!

    @AfterEach
    fun clearHooks() {
        SeatMapTestHooks.afterSnapshotRead = null
    }

    private fun hold(seatId: Long, userId: Long) {
        val r = http.send(
            HttpRequest.newBuilder(URI.create("http://localhost:$port/api/schedules/$s/seats/$seatId/hold"))
                .header(USER_ID_HEADER, userId.toString()).POST(HttpRequest.BodyPublishers.noBody()).build(),
            HttpResponse.BodyHandlers.ofString(),
        )
        assertEquals(201, r.statusCode(), r.body())
    }

    private fun connections(): Double = meters.find(M_CONNECTIONS).gauge()?.value() ?: -1.0

    /** 소켓 SSE 클라이언트 — 요청을 보내 두고, [status] · [next]는 응답 머리가 온 뒤 읽는다(청크 인코딩을 푼다) */
    private inner class Sse(scheduleId: Long) : AutoCloseable {
        private val socket = Socket("localhost", port).apply { soTimeout = 15_000 }
        private val raw = socket.getInputStream()
        private var reader: BufferedReader? = null
        var status = 0
            private set

        init {
            socket.getOutputStream().apply {
                write("GET /api/schedules/$scheduleId/seats/stream HTTP/1.1\r\nHost: localhost\r\nAccept: text/event-stream\r\n\r\n".toByteArray())
                flush()
            }
        }

        fun open(): Sse {
            status = line(raw).split(" ")[1].toInt()
            var chunked = false
            while (true) {
                val h = line(raw)
                if (h.isEmpty()) break
                if (h.lowercase().startsWith("transfer-encoding:") && "chunked" in h.lowercase()) chunked = true
            }
            reader = BufferedReader(InputStreamReader(if (chunked) Dechunk(raw) else raw, Charsets.UTF_8))
            return this
        }

        /** 다음 이벤트(이름 · data JSON) — 주석(하트비트)은 건너뛴다 */
        fun next(): Pair<String, JsonNode> {
            val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(15)
            var name: String? = null
            var data: String? = null
            while (true) {
                check(System.nanoTime() < until) { "15초 안에 이벤트가 오지 않았다(하트비트만)" }
                val l = reader!!.readLine() ?: error("스트림이 끝났다")
                when {
                    l.startsWith("event:") -> name = l.removePrefix("event:").trim()
                    l.startsWith("data:") -> data = l.removePrefix("data:")
                    l.isEmpty() && data != null -> return (name ?: "message") to mapper.readTree(data)
                }
            }
        }

        /** 뒤에서 계속 읽어 change 이벤트를 쌓는다(큰 change가 와도 이 클라이언트는 막히지 않는다) */
        val changes = java.util.concurrent.LinkedBlockingQueue<JsonNode>()

        fun readInBackground(): Sse {
            Thread({
                runCatching {
                    while (true) {
                        val l = reader!!.readLine() ?: break
                        if (l.startsWith("data:") && l.startsWith("data:[{\"seatId\"") && !l.contains("\"section\"")) changes.add(mapper.readTree(l.removePrefix("data:")))
                    }
                }
            }, "sse-y").apply { isDaemon = true }.start()
            return this
        }

        override fun close() = socket.close()
    }

    private fun line(input: InputStream): String {
        val sb = StringBuilder()
        while (true) {
            val c = input.read()
            if (c < 0 || c == '\n'.code) return sb.toString().trimEnd('\r')
            sb.append(c.toChar())
        }
    }

    /** HTTP/1.1 청크 인코딩 풀기 — 여러 바이트 읽기는 지금 청크에 남은 만큼만 한 번 읽는다(기본 구현은 버퍼가 찰 때까지 막힌다) */
    private inner class Dechunk(private val input: InputStream) : InputStream() {
        private var left = 0

        private fun nextChunk(): Boolean {
            if (left > 0) return true
            var size = line(input)
            if (size.isEmpty()) size = line(input)
            left = size.substringBefore(';').trim().toInt(16)
            return left > 0
        }

        override fun read(): Int {
            if (!nextChunk()) return -1
            left--
            return input.read()
        }

        override fun read(b: ByteArray, off: Int, len: Int): Int {
            if (len == 0) return 0
            if (!nextChunk()) return -1
            val n = input.read(b, off, minOf(len, left))
            if (n > 0) left -= n
            return n
        }
    }

    private fun JsonNode.availability(): Map<Long, Boolean> = associate { it.get("seatId").asLong() to it.get("available").asBoolean() }

    @Test
    fun `연결 직후 snapshot = GET과 같은 배열 · 선점하면 change로 바뀐 좌석만`() {
        val a = createSeat(1).id!!
        val b = createSeat(2).id!!
        Sse(s).use { sse ->
            assertEquals(200, sse.open().status)
            val (name, snapshot) = sse.next()
            assertEquals("snapshot", name)
            assertEquals(mapOf(a to true, b to true), snapshot.availability())
            assertEquals(setOf("seatId", "section", "rowNo", "seatNo", "available"), snapshot.first().fieldNames().asSequence().toSet())
            hold(a, 100)
            val (n2, change) = sse.next()
            assertEquals("change", n2)
            assertEquals(mapOf(a to false), change.availability(), "바뀐 좌석만 · 보낼 때의 상태")
            assertEquals(setOf("seatId", "available"), change.first().fieldNames().asSequence().toSet())
        }
    }

    @Test
    fun `DV-4 — 첫 맵을 읽은 뒤 · 보내기 전에 커밋된 선점도 change로 온다(구독 먼저)`() {
        val a = createSeat(1).id!!
        val read = CountDownLatch(1)
        val release = CountDownLatch(1)
        SeatMapTestHooks.afterSnapshotRead = { id -> if (id == s) { read.countDown(); release.await(30, TimeUnit.SECONDS) } }
        Sse(s).use { sse ->
            assertTrue(read.await(30, TimeUnit.SECONDS), "연결이 첫 맵을 읽고 멈춘다")
            hold(a, 100)
            release.countDown()
            assertEquals(200, sse.open().status)
            val (name, snapshot) = sse.next()
            assertEquals("snapshot", name)
            assertEquals(mapOf(a to true), snapshot.availability(), "첫 맵은 선점 전에 읽었다")
            val (n2, change) = sse.next()
            assertEquals("change", n2)
            assertEquals(mapOf(a to false), change.availability(), "그 사이의 선점을 놓치지 않는다")
        }
    }

    @Test
    fun `끊으면 구독이 정리된다 — 연결 수 지표가 돌아온다`() {
        createSeat(1)
        awaitConnections(0.0, "앞 시험이 닫은 연결이 먼저 정리된다")
        val sse = Sse(s).open()
        sse.next()
        assertEquals(1.0, connections())
        sse.close()
        awaitConnections(0.0, "끊긴 연결이 정리되지 않았다")
    }

    private fun awaitConnections(expected: Double, why: String) {
        val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(15)
        while (connections() != expected) {
            assertTrue(System.nanoTime() < until, "$why: ${connections()}")
            Thread.sleep(100)
        }
    }

    @Autowired lateinit var push: SeatMapPush
    @Autowired lateinit var changes: SeatMapChanges

    @Suppress("UNCHECKED_CAST")
    private fun subscriptionKeys(): Set<Long> =
        (SeatMapPush::class.java.getDeclaredField("bySchedule").apply { isAccessible = true }.get(push) as Map<Long, Any>).keys

    private fun awaitConnectionsAtMost(n: Double, why: String, seconds: Long = 30) {
        val until = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds)
        while (connections() > n) {
            assertTrue(System.nanoTime() < until, "$why: ${connections()}")
            Thread.sleep(100)
        }
    }

    @Test
    fun `D — 회차 여러 개를 열고 닫으면 회차별 구독 맵에 그 회차 키가 남지 않는다`() {
        val ids = (1..5).map {
            val sc = productScheduleRepository.save(com.jun.labs.seatreservation.domain.ProductSchedule(productId = schedule.productId, startsAt = schedule.startsAt))
            productSeatRepository.save(com.jun.labs.seatreservation.domain.ProductSeat(scheduleId = sc.id!!, section = "A", rowNo = 1, seatNo = 1))
            sc.id!!
        }
        ids.forEach { id -> Sse(id).use { assertEquals(200, it.open().status); assertEquals("snapshot", it.next().first) } }
        awaitConnections(0.0, "닫은 연결 정리")
        assertEquals(emptySet(), subscriptionKeys().intersect(ids.toSet()), "마지막 구독이 빠진 회차 키는 지운다")
    }

    @Test
    fun `F2 — 읽지 않는 연결 X가 있어도 Y는 5초 안에 change를 받는다 · X는 막힘 상한을 넘으면 닫힌다`() {
        jdbcTemplate.update(
            "INSERT INTO product_seat (schedule_id, section, row_no, seat_no, status) SELECT ?, 'A', (i - 1) / 50 + 1, (i - 1) % 50 + 1, 'AVAILABLE' FROM generate_series(1, 5000) i", s,
        )
        val seatIds = jdbcTemplate.queryForList("SELECT id FROM product_seat WHERE schedule_id = ? ORDER BY id", Long::class.java, s)
        val target = seatIds.last()
        awaitConnections(0.0, "앞 시험의 연결 정리")
        // X: 작은 수신 버퍼 · 첫 맵까지만 읽고 그 뒤 읽지 않는다
        val x = Socket().apply { receiveBufferSize = 1024; connect(java.net.InetSocketAddress("127.0.0.1", this@SeatMapPushTest.port)) }
        x.getOutputStream().apply { write("GET /api/schedules/$s/seats/stream HTTP/1.1\r\nHost: localhost\r\nAccept: text/event-stream\r\n\r\n".toByteArray()); flush() }
        x.soTimeout = 15_000
        val seen = StringBuilder()
        val buf = ByteArray(8192)
        while (true) {
            val n = x.getInputStream().read(buf)
            check(n >= 0) { "X 스트림이 끝났다" }
            seen.append(String(buf, 0, n, Charsets.UTF_8))
            val i = seen.indexOf("event:snapshot")
            if (i >= 0 && seen.indexOf("\n\n", i) > 0) break
        }
        Sse(s).use { y ->
            assertEquals(200, y.open().status)
            assertEquals("snapshot", y.next().first)
            y.readInBackground()
            repeat(20) { changes.publish(s, seatIds.dropLast(1)); Thread.sleep(100) } // 큰 변경(4999석) 신호 — X의 소켓 버퍼를 채운다
            Thread.sleep(1_000)
            y.changes.clear()
            val t0 = System.nanoTime()
            hold(target, 100)
            var gotMs = -1L
            while ((System.nanoTime() - t0) < TimeUnit.SECONDS.toNanos(5)) {
                val ev = y.changes.poll(200, TimeUnit.MILLISECONDS) ?: continue
                if (ev.any { it.get("seatId").asLong() == target && !it.get("available").asBoolean() }) {
                    gotMs = (System.nanoTime() - t0) / 1_000_000
                    break
                }
            }
            assertTrue(gotMs in 0..5_000, "Y가 5초 안에 target change를 받는다(실제 ${gotMs}ms)")
            awaitConnectionsAtMost(1.0, "읽지 않는 X는 막힘 상한(10초)을 넘으면 닫힌다(Y만 남는다)")
        }
        runCatching { x.close() }
    }

    @Test
    fun `P1 — startAsync 뒤 attach 전 단계(addListener · timeout 설정)가 실패해도 그 컨텍스트는 정확히 한 번 완료된다`() {
        createSeat(1)
        awaitConnections(0.0, "앞 시험의 연결 정리")
        for (step in listOf("addListener", "setTimeout")) {
            val async = CountingAsyncContext(failOn = step)
            assertTrue(runCatching { push.open(s, async.request(), org.springframework.mock.web.MockHttpServletResponse()) }.isFailure, "$step 실패는 다시 던진다")
            assertEquals(1, async.completes.get(), "$step — complete() 정확히 1번")
            assertEquals(0.0, connections(), step)
            assertTrue(s !in subscriptionKeys(), "$step — 구독이 남지 않는다")
        }
    }

    @Test
    fun `R3-E — 쓰기 오류는 닫힘 경로로 가서 비동기 컨텍스트까지 완료한다`() {
        createSeat(1)
        awaitConnections(0.0, "앞 시험의 연결 정리")
        val req = org.springframework.mock.web.MockHttpServletRequest("GET", "/x").apply { isAsyncSupported = true }
        val failing = object : jakarta.servlet.ServletOutputStream() {
            override fun isReady() = true
            override fun setWriteListener(listener: jakarta.servlet.WriteListener) = listener.onWritePossible()
            override fun write(b: Int) = throw java.io.IOException("주입: 쓰기 오류")
            override fun write(b: ByteArray, off: Int, len: Int) = throw java.io.IOException("주입: 쓰기 오류")
        }
        val res = object : org.springframework.mock.web.MockHttpServletResponse() {
            override fun getOutputStream(): jakarta.servlet.ServletOutputStream = failing
        }
        push.open(s, req, res)
        assertTrue(!req.isAsyncStarted, "비동기 컨텍스트가 완료됐다")
        assertEquals(0.0, connections())
        assertTrue(s !in subscriptionKeys(), "구독이 남지 않는다")
    }

    @Test
    fun `R2-F — open 중 비동기 시작 · 출력 준비가 실패하면 구독과 연결 수가 남지 않는다`() {
        createSeat(1)
        awaitConnections(0.0, "앞 시험의 연결 정리")
        val noAsync = org.springframework.mock.web.MockHttpServletRequest("GET", "/x").apply { isAsyncSupported = false }
        assertTrue(runCatching { push.open(s, noAsync, org.springframework.mock.web.MockHttpServletResponse()) }.isFailure, "startAsync 실패")
        assertEquals(0.0, connections())
        assertTrue(s !in subscriptionKeys(), "구독이 남지 않는다")
        val async = org.springframework.mock.web.MockHttpServletRequest("GET", "/x").apply { isAsyncSupported = true }
        val noOut = object : org.springframework.mock.web.MockHttpServletResponse() {
            override fun getOutputStream(): jakarta.servlet.ServletOutputStream = throw IllegalStateException("주입: 출력 준비 실패")
        }
        assertTrue(runCatching { push.open(s, async, noOut) }.isFailure, "출력 준비 실패")
        assertEquals(0.0, connections())
        assertTrue(s !in subscriptionKeys(), "구독이 남지 않는다")
    }

    @Test
    fun `OQ2 — 1만 석 첫 맵의 끝이 하트비트를 기다리지 않고 나간다(연결부터 첫 맵 끝까지 5회 모두 300ms 안)`() {
        jdbcTemplate.update(
            "INSERT INTO product_seat (schedule_id, section, row_no, seat_no, status) SELECT ?, 'A', (i - 1) / 50 + 1, (i - 1) % 50 + 1, 'AVAILABLE' FROM generate_series(1, 10000) i", s,
        )
        awaitConnections(0.0, "앞 시험의 연결 정리")
        Sse(s).use { it.open(); it.next() } // 예열(JIT · 연결 풀)
        val took = (1..5).map { i ->
            awaitConnections(0.0, "앞 연결 정리")
            Thread.sleep((Math.random() * 1000).toLong()) // 하트비트 위상과 무관하게
            val t0 = System.nanoTime()
            Sse(s).use { sse ->
                sse.open()
                val (name, snapshot) = sse.next()
                assertEquals("snapshot", name)
                assertEquals(10_000, snapshot.size(), "회 $i")
            }
            (System.nanoTime() - t0) / 1_000_000
        }
        assertTrue(took.all { it < 300 }, "연결부터 첫 맵 끝까지(ms): $took")
    }

    @Test
    fun `회차 없음은 스트림을 열기 전에 404`() {
        val before = connections()
        Sse(987_654_321).use { assertEquals(404, it.open().status) }
        assertEquals(before, connections(), "구독이 남지 않는다")
    }
}
