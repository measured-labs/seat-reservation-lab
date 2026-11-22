package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.SeatReservationApplication
import com.jun.labs.seatreservation.adr019.Adr019Base
import com.jun.labs.seatreservation.adr019.NO_SUCH_SCHEDULE
import com.jun.labs.seatreservation.adr019.parseSeatMap
import com.jun.labs.seatreservation.api.USER_ID_HEADER
import com.jun.labs.seatreservation.support.PIN_A_OFF
import com.jun.labs.seatreservation.support.PIN_CLEANUP_OFF
import com.jun.labs.seatreservation.support.PIN_C_OFF
import com.jun.labs.seatreservation.support.PIN_FLYWAY_BASE
import com.jun.labs.seatreservation.support.PIN_INC_OFF
import com.jun.labs.seatreservation.support.PIN_METHOD_NONE
import com.jun.labs.seatreservation.support.PIN_SAFETY_OFF
import com.jun.labs.seatreservation.support.PIN_SHAPE_ONE_SHOT
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.builder.SpringApplicationBuilder
import org.springframework.context.ApplicationContext
import org.springframework.context.ApplicationListener
import org.springframework.context.ConfigurableApplicationContext
import org.springframework.context.event.ContextClosedEvent
import org.springframework.http.MediaType
import org.springframework.util.unit.DataSize
import org.testcontainers.containers.PostgreSQLContainer
import java.io.ByteArrayInputStream
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpHeaders
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.time.Duration
import java.util.concurrent.ConcurrentHashMap
import java.util.zip.GZIPInputStream
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertTrue
import kotlin.test.fail

/*
 * ADR-019 task 02a-blind — 바이트 캐시 손잡이 `seat.seat-map.cache-form` · `seat.seat-map.bytes-encoding` 계약 테스트 공용 장치
 * (구현 미열람 · 1차 기준 db47b8ea3 · 2차 기준 2f1a86287 — 재합의 2).
 * 계약 = docs/plans/2026-11-22/adr-019-measurement/test-contract-bytes.md(§1 설정 · §2 HTTP · §3 캐시 동작) + 같은 폴더 requirement-spec Q/A 13 · 15 · M7
 *      + 1단계 계약(adr-019-seat-map-query/requirement-spec §2 · test-contract.md).
 * 담는 형태(bytes-encoding)는 하나다(Q/A 15) — 기대 Content-Encoding은 [Adr019BytesBase.expectGzip]이 (요청 · 담는 형태 · 응답 압축 설정)으로 정한다.
 *
 * '같은 상태의 objects 응답'(§2 · M7)의 기준은 [ObjectsOracle] — 같은 DB(이 컨텍스트의 PostgreSQL 컨테이너)를 보는 두 번째 앱을
 * 캐시 없음(mode none) · cache-form objects · 응답 압축 끔으로 띄워, Accept-Encoding 없이 받은 본문 바이트다(캐시가 없어 늘 지금 DB 상태).
 * 바이트 캐시 응답은 실제 포트(RANDOM_PORT) HTTP로만 본다 — 응답 압축(`server.compression.*`)은 서블릿 컨테이너 기능이라 MockMvc에 없다.
 * java.net.http.HttpClient는 Accept-Encoding을 스스로 붙이지 않고 본문을 풀지도 않는다(받은 바이트 그대로).
 */

// ── 설정 키(test-contract-bytes §1) ─────────────────────────────────────────────────────────
const val CACHE_FORM_KEY = "seat.seat-map.cache-form"
const val F_BYTES = "$CACHE_FORM_KEY=bytes"
const val F_OBJECTS = "$CACHE_FORM_KEY=objects"
const val BYTES_ENCODING_KEY = "seat.seat-map.bytes-encoding"
const val E_GZIP = "$BYTES_ENCODING_KEY=gzip"
const val E_IDENTITY = "$BYTES_ENCODING_KEY=identity"
const val COMPRESSION_ON = "server.compression.enabled=true"
const val COMPRESSION_OFF = "server.compression.enabled=false"

// IntegrationTest와 같은 고정 키(@SpringBootTest를 다시 다는 하위 클래스는 모두 다시 적어야 한다 — IntegrationTest 머리말)
const val B_SCHED_OFF = "seat.hold.expiry-scheduler-enabled=false"
const val B_COMP_SCHED_OFF = "seat.compensation.scheduler-enabled=false"

const val ACCEPT_GZIP = "gzip"

/** 받은 그대로의 HTTP 응답(본문 바이트 · 헤더). */
class RawHttp(val status: Int, val headers: HttpHeaders, val body: ByteArray) {
    val contentEncoding: String? get() = headers.firstValue("Content-Encoding").orElse(null)
    val contentType: String? get() = headers.firstValue("Content-Type").orElse(null)
    val isGzipEncoded: Boolean get() = contentEncoding?.trim()?.equals("gzip", ignoreCase = true) == true

    /** Content-Encoding이 gzip이면 한 번 푼 본문, 아니면 본문 그대로. */
    fun decodedOnce(): ByteArray = if (isGzipEncoded) gunzip(body) else body

    override fun toString(): String =
        "HTTP $status Content-Encoding=$contentEncoding Content-Type=$contentType body(${body.size}B)=${preview(decodedOnceOrRaw())}"

    private fun decodedOnceOrRaw(): ByteArray = runCatching { decodedOnce() }.getOrDefault(body)
}

fun isGzipMagic(b: ByteArray): Boolean = b.size >= 2 && b[0] == 0x1f.toByte() && b[1] == 0x8b.toByte()

fun gunzip(b: ByteArray): ByteArray = GZIPInputStream(ByteArrayInputStream(b)).use { it.readBytes() }

fun preview(b: ByteArray, n: Int = 300): String = String(b, Charsets.UTF_8).take(n)

/** 바이트 단위 같음 — 다르면 첫 차이 위치와 앞뒤를 보여 준다. */
fun assertSameBytes(expected: ByteArray, actual: ByteArray, why: String) {
    if (expected.contentEquals(actual)) return
    val i = (0 until minOf(expected.size, actual.size)).firstOrNull { expected[it] != actual[it] } ?: minOf(expected.size, actual.size)
    val from = maxOf(0, i - 40)
    fail(
        "$why — objects 응답과 바이트 단위로 같아야 한다(M7 · test-contract-bytes §2). 길이 기대 ${expected.size} · 실제 ${actual.size} · 첫 차이 @$i\n" +
            "  기대: …${String(expected.copyOfRange(from, minOf(expected.size, i + 40)), Charsets.UTF_8)}…\n" +
            "  실제: …${String(actual.copyOfRange(from, minOf(actual.size, i + 40)), Charsets.UTF_8)}…",
    )
}

private val HTTP: HttpClient = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build()

fun rawGet(port: Int, path: String, acceptEncoding: String? = null, accept: String? = null): RawHttp {
    val b = HttpRequest.newBuilder(URI.create("http://localhost:$port$path")).timeout(Duration.ofSeconds(60)).GET()
    if (acceptEncoding != null) b.header("Accept-Encoding", acceptEncoding)
    if (accept != null) b.header("Accept", accept)
    val r = HTTP.send(b.build(), HttpResponse.BodyHandlers.ofByteArray())
    return RawHttp(r.statusCode(), r.headers(), r.body())
}

fun rawPost(port: Int, path: String, userId: Long): RawHttp {
    val r = HTTP.send(
        HttpRequest.newBuilder(URI.create("http://localhost:$port$path")).timeout(Duration.ofSeconds(60))
            .header(USER_ID_HEADER, userId.toString()).POST(HttpRequest.BodyPublishers.noBody()).build(),
        HttpResponse.BodyHandlers.ofByteArray(),
    )
    return RawHttp(r.statusCode(), r.headers(), r.body())
}

/**
 * '같은 상태의 objects 응답' 기준 앱 — 같은 PostgreSQL을 보는 두 번째 업무 앱(mode none · cache-form objects · 압축 끔).
 * 컨테이너(JDBC URL)마다 한 번 띄워 그 컨테이너를 가진 테스트 컨텍스트가 닫힐 때 함께 닫는다(컨텍스트 캐시에서 밀려나거나 JVM이 끝날 때).
 * JVM 끝까지 두면 밀려난 컨텍스트 수만큼 기준 앱이 쌓여 전체 시험이 힙 부족으로 끝나지 않았다(task 02a-leak · 힙 덤프 GC root).
 * 기동 인자는 IntegrationTest 고정 키와 같고(옛 동작 고정 · 스케줄러 끔),
 * 명령줄 인자라 application.yml보다 우선한다. 'test' 프로필은 테스트 클래스패스의 config/application.properties가 더한다.
 */
object ObjectsOracle {
    private val apps = ConcurrentHashMap<String, ConfigurableApplicationContext>()

    init {
        Runtime.getRuntime().addShutdownHook(Thread { apps.values.forEach { runCatching { it.close() } } })
    }

    /** [owner] = [pg]를 빈으로 가진 테스트 컨텍스트 — 그것이 닫힐 때(컨테이너가 멈추기 전) 기준 앱도 닫는다. */
    fun port(pg: PostgreSQLContainer<*>, owner: ConfigurableApplicationContext): Int {
        val url = pg.jdbcUrl
        val ctx = apps.computeIfAbsent(url) {
            boot(pg).also {
                owner.addApplicationListener(object : ApplicationListener<ContextClosedEvent> {
                    override fun onApplicationEvent(event: ContextClosedEvent) {
                        if (event.applicationContext === owner) apps.remove(url)?.let { app -> runCatching { app.close() } }
                    }
                })
            }
        }
        return assertNotNull(ctx.environment.getProperty("local.server.port"), "objects 기준 앱의 포트").toInt()
    }

    private fun boot(pg: PostgreSQLContainer<*>): ConfigurableApplicationContext {
        val props = listOf(
            "spring.datasource.url=${pg.jdbcUrl}",
            "spring.datasource.username=${pg.username}",
            "spring.datasource.password=${pg.password}",
            "server.port=0",
            "seat.seat-map.mode=none",
            F_OBJECTS,
            COMPRESSION_OFF,
            B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF,
            PIN_SHAPE_ONE_SHOT, PIN_FLYWAY_BASE,
            "spring.main.banner-mode=off",
        )
        return SpringApplicationBuilder(SeatReservationApplication::class.java).run(*props.map { "--$it" }.toTypedArray())
    }
}

/**
 * 바이트 캐시 시험 공통 기반 — [Adr019Base](선점 · 해제 · 지표 도우미) 위에 실제 포트 GET(받은 바이트 그대로)과 objects 기준 응답.
 * 하위 클래스는 RANDOM_PORT `@SpringBootTest`로 모드 · 형태 · 압축 키를 준다.
 */
abstract class Adr019BytesBase : Adr019Base() {

    @Autowired lateinit var appCtx: ApplicationContext

    private val oraclePort: Int by lazy { ObjectsOracle.port(appCtx.getBean(PostgreSQLContainer::class.java), appCtx as ConfigurableApplicationContext) }

    fun mapPath(scheduleId: Long): String = "/api/schedules/$scheduleId/seats"

    /** 이 앱(바이트 캐시 쪽)의 맵 GET — [acceptEncoding] null = Accept-Encoding 헤더 없음. */
    fun getMap(scheduleId: Long = s, acceptEncoding: String? = null): RawHttp = rawGet(port, mapPath(scheduleId), acceptEncoding)

    fun getMap(scheduleId: Long = s, gzip: Boolean): RawHttp = getMap(scheduleId, if (gzip) ACCEPT_GZIP else null)

    /** 같은 DB의 지금 상태에 대한 objects 응답(200) 본문 바이트 — 1단계 응답 모양(필드 5개 · seatId 오름차순)도 함께 확인한다. */
    fun objectsBody(scheduleId: Long = s, why: String = "objects 기준"): ByteArray {
        val r = rawGet(oraclePort, mapPath(scheduleId))
        assertEquals(200, r.status, "$why — objects 기준 앱 GET 200: $r")
        assertFalse(r.isGzipEncoded, "$why — 기준 앱은 압축 없이 답한다: $r")
        parseSeatMap(objectMapper, String(r.body, Charsets.UTF_8), why)
        return r.body
    }

    /** objects 기준 앱의 지금 응답(상태 · 헤더 · 바이트) — 404 · 406 · none 대조용 */
    fun objectsRaw(scheduleId: Long = s, acceptEncoding: String? = null, accept: String? = null): RawHttp =
        rawGet(oraclePort, mapPath(scheduleId), acceptEncoding, accept)

    /** 이 앱의 맵 GET — Accept 헤더까지(406 시험) */
    fun getMapAccept(accept: String, acceptEncoding: String? = null, scheduleId: Long = s): RawHttp =
        rawGet(port, mapPath(scheduleId), acceptEncoding, accept)

    /** 이 컨텍스트가 담는 형태(§1 — 키가 없으면 기본 gzip) */
    val storedEncoding: String get() = (env.getProperty(BYTES_ENCODING_KEY) ?: "gzip").trim().lowercase()

    /** 이 컨텍스트의 서버 응답 압축(`server.compression.enabled` — 없으면 끔) */
    val compressionOn: Boolean get() = env.getProperty("server.compression.enabled", Boolean::class.java, false)

    /** 응답 압축의 최소 크기(Spring Boot 기본 2KB) — identity를 담고 압축 켬일 때, 이보다 작은 본문은 압축 여부를 서버 설정에 맡긴다 */
    private val compressionMinBytes: Long get() =
        env.getProperty("server.compression.min-response-size")?.let { DataSize.parse(it).toBytes() } ?: 2048L

    /**
     * 기대 Content-Encoding(test-contract-bytes §1 · §2 — 재합의 2):
     * - 요청이 gzip을 받지 않음 → 압축 없음(false) — gzip을 담았어도 풀어서 낸다.
     * - gzip을 받는 요청 + gzip을 담음 → gzip(true) — 응답 압축 켬 · 끔 무관.
     * - gzip을 받는 요청 + identity를 담음 → 응답 압축 설정을 따른다: 끔 = false · 켬 = true(한 겹).
     *   단 켬이어도 최소 크기보다 작은 본문은 서버 설정(min-response-size)이 정하므로 null(어느 쪽이든 — 그래도 gzip이면 한 겹이어야 한다).
     */
    fun expectGzip(gzipRequested: Boolean, jsonSize: Int): Boolean? = when {
        !gzipRequested -> false
        storedEncoding == "gzip" -> true
        !compressionOn -> false
        jsonSize >= compressionMinBytes -> true
        else -> null
    }

    fun assertJsonContentType(r: RawHttp, why: String) {
        val ct = assertNotNull(r.contentType, "$why — Content-Type이 있다: $r")
        assertTrue(MediaType.APPLICATION_JSON.equalsTypeAndSubtype(MediaType.parseMediaType(ct)), "$why — Content-Type은 application/json(§2): $r")
    }

    /**
     * §2 규칙 — 200 · application/json · 기대 Content-Encoding([expectGzip])이 gzip이면 Content-Encoding gzip이고 한 번 풀면(두 번 압축 없음)
     * [expected]와 바이트 같음, 아니면 압축 없는 본문이 [expected]와 바이트 같음. 기대가 '어느 쪽이든'이면 받은 Content-Encoding대로 본다.
     */
    fun assertBytesResponse(r: RawHttp, gzipRequested: Boolean, expected: ByteArray, why: String) {
        assertEquals(200, r.status, "$why — 200: $r")
        assertJsonContentType(r, why)
        val want = expectGzip(gzipRequested, expected.size)
        val ctx = "담는 형태 $storedEncoding · 응답 압축 ${if (compressionOn) "켬" else "끔"} · 요청 ${if (gzipRequested) "gzip 받음" else "gzip 안 받음"}"
        if (want == true || (want == null && r.isGzipEncoded)) {
            assertTrue(r.isGzipEncoded, "$why — $ctx → Content-Encoding: gzip(§1 · §2): $r")
            assertTrue(isGzipMagic(r.body), "$why — Content-Encoding gzip이면 본문이 gzip 스트림이다: $r")
            val once = runCatching { gunzip(r.body) }.getOrElse {
                fail("$why — Content-Encoding gzip 본문이 온전한 gzip이 아니다(깨진 본문을 그대로 냈다 — §3 · 리뷰 B1): $it · body ${r.body.size}B")
            }
            assertFalse(isGzipMagic(once), "$why — 한 번 풀면 JSON이다(이중 압축 없음 — §2 · M7): ${preview(once, 40)}")
            assertSameBytes(expected, once, "$why(gzip을 한 번 푼 본문)")
        } else {
            val ce = r.contentEncoding
            assertTrue(ce == null || ce.trim().equals("identity", ignoreCase = true), "$why — $ctx → 압축 없음(§1 · §2): $r")
            assertFalse(isGzipMagic(r.body), "$why — 압축 없는 JSON이다: $r")
            assertSameBytes(expected, r.body, "$why(압축 없는 본문)")
        }
    }

    /** GET 한 번 + [assertBytesResponse] — [expected] 기본 = 지금 DB의 objects 응답 */
    fun assertGet(gzip: Boolean, why: String, scheduleId: Long = s, expected: ByteArray = objectsBody(scheduleId, "$why 기준")): RawHttp {
        val r = getMap(scheduleId, gzip)
        assertBytesResponse(r, gzip, expected, why)
        return r
    }

    /**
     * 캐시 모드에서 회차 맵을 캐시에 올리고 두 요청 형태(gzip 받음 · 안 받음)를 다 확인한다 — 마지막 두 GET(gzip · plain)은 `source=cache`여야 한다
     * (담는 형태는 하나지만 다른 형태 요청은 그때 변환한다 — §1 · 지표는 objects와 같은 규칙이라 변환해도 cache).
     * 반환 = 그때의 objects 바이트(캐시에 들어간 맵).
     */
    fun primeBoth(scheduleId: Long = s, why: String = "캐시 준비"): ByteArray {
        val o = objectsBody(scheduleId, "$why 기준")
        assertGet(false, "$why 1(plain)", scheduleId, o)
        val c0 = requests("cache")
        assertGet(true, "$why 2(gzip)", scheduleId, o)
        assertGet(false, "$why 3(plain)", scheduleId, o)
        assertEquals(c0 + 2, requests("cache"), "$why — 맵을 한 번 읽은 뒤의 gzip · plain GET은 캐시에서 답한다(source=cache · 다른 형태 요청은 담은 형태에서 변환 — §1)")
        return o
    }

    fun assertNotFound(r: RawHttp, why: String) {
        assertEquals(404, r.status, "$why — 회차 없음 404(§2): $r")
        val body = r.decodedOnce()
        assertFalse(isGzipMagic(body), "$why — 404 본문도 한 번 풀면 JSON(이중 압축 없음): $r")
        assertEquals("SEAT_NOT_FOUND", objectMapper.readTree(body).get("code")?.asText(), "$why — 본문 code(1단계와 같음): $r")
    }

    val noSuchSchedule: Long get() = NO_SUCH_SCHEDULE
}
