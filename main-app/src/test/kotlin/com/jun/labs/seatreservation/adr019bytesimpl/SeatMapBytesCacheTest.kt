package com.jun.labs.seatreservation.adr019bytesimpl

import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.adr019impl.MAP_EVENT
import com.jun.labs.seatreservation.adr019impl.MAP_REDIS
import com.jun.labs.seatreservation.adr019impl.MAP_TTL
import com.jun.labs.seatreservation.adr019impl.M_REDIS_FAILURES
import com.jun.labs.seatreservation.adr019impl.SeatMapImplBase
import com.jun.labs.seatreservation.adr019impl.SeatMapTtlCases
import com.jun.labs.seatreservation.api.SeatMapController
import com.jun.labs.seatreservation.api.USER_ID_HEADER
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapRedis
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapTestHooks
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import org.junit.jupiter.api.Test
import org.mockito.ArgumentMatchers.any
import org.mockito.ArgumentMatchers.anyString
import org.mockito.Mockito
import org.mockito.Mockito.doThrow
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.context.ApplicationContext
import org.springframework.data.redis.RedisConnectionFailureException
import org.springframework.data.redis.core.StringRedisTemplate
import org.springframework.mock.web.MockHttpServletResponse
import org.springframework.context.annotation.Import
import org.springframework.test.annotation.DirtiesContext
import org.springframework.test.context.ActiveProfiles
import org.springframework.test.context.TestPropertySource
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean
import org.springframework.test.web.servlet.get
import org.springframework.test.web.servlet.post
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerAdapter
import org.testcontainers.containers.GenericContainer
import java.time.Duration
import java.util.Base64
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** MockMvc 위의 bytes 시험 공용 — gzip을 받는 GET(MockMvc는 서버 압축이 없다 — 이중 압축은 SeatMapBytesHttpTest가 본다) */
// 이 패키지의 설정 조합(형태 · 인코딩 · 압축 · 모드)마다 컨텍스트가 하나씩 생긴다 — 끝나면 닫아 전체 실행의 컨텍스트 캐시(최대 32 · 힙 2g)를 차지하지 않게 한다
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
abstract class SeatMapBytesBase : SeatMapImplBase() {
    @Autowired lateinit var adapter: RequestMappingHandlerAdapter
    @Autowired lateinit var view: SeatMapView

    fun gzipRaw(scheduleId: Long = s): MockHttpServletResponse =
        mockMvc.get("/api/schedules/$scheduleId/seats") { header("Accept-Encoding", "gzip") }.andReturn().response

    /** gzip GET의 본문(한 번 푼 것)이 압축 없는 GET 본문 · objects 변환기 출력과 같음을 단언하고 맵을 돌려준다 */
    fun sameBothWays(scheduleId: Long = s): Map<Long, Boolean> {
        val gz = gzipRaw(scheduleId)
        assertEquals(200, gz.status)
        assertEquals("gzip", gz.getHeader("Content-Encoding"))
        val unzipped = gunzipOnce(gz.contentAsByteArray)
        val plain = mapRaw(scheduleId)
        assertNull(plain.getHeader("Content-Encoding"))
        assertContentEquals(plain.contentAsByteArray, unzipped)
        assertContentEquals(objectsBytes(adapter, view.readDb(scheduleId)), unzipped, "objects 형태와 같은 바이트(같은 시점)")
        return map(scheduleId)
    }

    fun redisFailures(op: String) = meters.find(M_REDIS_FAILURES).tags("op", op).counter()?.count() ?: 0.0
}

/** ttl · bytes — 1단계 TTL 시험(경계 999ms/1s · 쓰기 무효화 없음 · 나이 지표)을 그대로 돌린다 + Redis에 닿지 않는다 */
@TestPropertySource(properties = [MAP_TTL, FORM_BYTES, "spring.data.redis.port=1"])
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class SeatMapBytesTtlTest : SeatMapTtlCases("ttl") {
    @Autowired lateinit var view: SeatMapView

    @Test
    fun `bytes로 답한다 · Redis에 닿지 않는다 · gzip 적중`() {
        assertTrue(view.servesBytes)
        val (a) = seats(1)
        map()
        val hit = requests("ttl", "cache")
        val gz = mockMvc.get("/api/schedules/$s/seats") { header("Accept-Encoding", "gzip") }.andReturn().response
        assertEquals("gzip", gz.getHeader("Content-Encoding"))
        assertEquals(mapOf(a to true), objectMapper.readTree(gunzipOnce(gz.contentAsByteArray)).associate { it.get("seatId").asLong() to it.get("available").asBoolean() })
        assertEquals(hit + 1, requests("ttl", "cache"), "gzip 요청도 같은 캐시 항목에서")
        assertNull(meters.find(M_REDIS_FAILURES).counter())
    }
}

/** event · bytes — 쓰기 커밋 뒤 무효화 · 캐시는 바이트를 들고 있다 · 세대 번호 경합(DV-1) */
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES])
class SeatMapBytesEventTest : SeatMapBytesBase() {

    @Test
    fun `캐시는 바이트를 들고 있다 — 신호 없는 직접 DB 변경은 안 보이고 · 선점 커밋 뒤 첫 GET은 DB`() {
        val (a, b) = seats(2)
        assertEquals(mapOf(a to true, b to true), sameBothWays())
        val hits = requests("event", "cache")
        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", b)
        assertEquals(mapOf(a to true, b to true), map(), "무효화 없이는 옛 바이트")
        assertEquals(hits + 1, requests("event", "cache"))
        jdbcTemplate.update("UPDATE product_seat SET status = 'AVAILABLE' WHERE id = ?", b)
        hold(a, 100)
        val db = requests("event", "db")
        assertEquals(mapOf(a to false, b to true), sameBothWays(), "선점 커밋 → 무효화 → 새 바이트")
        assertEquals(db + 1, requests("event", "db"), "무효화 뒤 첫 GET만 DB")
    }

    @Test
    fun `DV-1 — DB를 읽은 뒤 · 바이트 적재 전에 선점이 커밋되면 옛 바이트는 캐시에 남지 않는다`() {
        val (a) = seats(1)
        val read = CountDownLatch(1)
        val release = CountDownLatch(1)
        val once = AtomicBoolean()
        SeatMapTestHooks.afterDbRead = { id ->
            if (id == s && once.compareAndSet(false, true)) {
                read.countDown()
                release.await(30, TimeUnit.SECONDS)
            }
        }
        val pool = Executors.newSingleThreadExecutor()
        try {
            val first = pool.submit<Map<Long, Boolean>> { map() }
            assertTrue(read.await(30, TimeUnit.SECONDS), "조회가 DB를 읽고 멈춘다")
            hold(a, 100)
            release.countDown()
            assertEquals(mapOf(a to true), first.get(30, TimeUnit.SECONDS), "멈춘 조회 자신은 읽은 시점의 맵")
        } finally {
            pool.shutdownNow()
            SeatMapTestHooks.afterDbRead = null
        }
        assertEquals(mapOf(a to false), sameBothWays(), "옛 바이트가 캐시에 남지 않았다(세대 번호)")
    }
}

/** none · bytes — 담을 캐시가 없어 효과가 없다: 기동하고 응답 · 지표가 objects와 같다(gzip을 받아도 서버 압축 설정대로 — MockMvc에서는 압축 없음) */
@TestPropertySource(properties = [FORM_BYTES])
class SeatMapBytesNoneTest : SeatMapBytesBase() {
    @Test
    fun `none + bytes는 objects와 같다`() {
        assertFalse(view.servesBytes)
        val seats = mixedSeats(5)
        val db = requests("none", "db")
        val gz = gzipRaw()
        assertNull(gz.getHeader("Content-Encoding"))
        assertContentEquals(golden(seats).toByteArray(), gz.contentAsByteArray)
        assertContentEquals(golden(seats).toByteArray(), mapRaw().contentAsByteArray)
        assertEquals(db + 2, requests("none", "db"))
        assertEquals(0.0, requests("none", "cache"))
        assertEquals(404, mapRaw(987_654_321).status)
    }
}

/** Accept-Encoding 판정(Tomcat 10.1 응답 압축 CompressionConfig.useCompression과 같은 판정) — 표는 ACCEPT_ENCODING_TABLE(실제 서버 시험과 공용) */
class SeatMapAcceptsGzipTest {
    @Test
    fun `gzip 토큰이 q 0보다 크게 있으면 true — 표 전부`() {
        for ((lines, gzip) in ACCEPT_ENCODING_TABLE) assertEquals(gzip, SeatMapController.acceptsGzip(lines), "$lines")
        for (h in listOf("gzip", "GZip", "deflate, gzip", "gzip;q=0.5", " br ; q=1 , gzip ")) assertTrue(SeatMapController.acceptsGzip(listOf(h)), h)
        for (h in listOf(null, "", "deflate", "br", "*", "x-gzip", "gzipx")) assertFalse(SeatMapController.acceptsGzip(listOfNotNull(h)), "$h")
    }
}

/** redis · bytes — 1단계 TTL 시험 그대로 + 값 형식 · 읽을 수 없는 값 · 쓰기 실패 · gzip 적중 */
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES])
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class SeatMapBytesRedisTest : SeatMapTtlCases("redis") {
    @Autowired lateinit var redis: StringRedisTemplate
    @MockitoSpyBean lateinit var seatMapRedis: SeatMapRedis

    private fun key() = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}$s"
    private fun failures(op: String) = meters.find(M_REDIS_FAILURES).tags("op", op).counter()?.count() ?: 0.0

    @Test
    fun `Redis 값 = 회차 · 세대 · 읽기 시작 시각 · gzip · 길이 · CRC32 · base64 — objects 키는 쓰지 않는다 · 적중의 gzip은 그 바이트 그대로`() {
        val (a) = seats(1)
        val failures0 = failures("get") + failures("put")
        val plain = mapRaw().contentAsByteArray
        val raw = assertNotNull(redis.opsForValue().get(key()))
        val parts = raw.split(' ', limit = 7)
        assertEquals(7, parts.size, raw)
        assertEquals(s.toString(), parts[0], "자기 회차")
        assertEquals("0", parts[1], "초기화 세대(없으면 0)")
        assertEquals(clock.instant().toString(), parts[2], "읽기 시작 시각")
        assertEquals("gzip", parts[3], "담은 형태(기본 gzip)")
        val stored = Base64.getDecoder().decode(parts[6])
        assertEquals(stored.size.toString(), parts[4], "본문 바이트 수")
        assertEquals(bytesValueCrc(parts.take(5).joinToString(" "), stored), parts[5], "무결성 CRC32(머리 다섯 칸 + 본문)")
        assertContentEquals(plain, gunzipOnce(stored))
        assertFalse(redis.hasKey("${SeatMapView.REDIS_KEY_PREFIX}$s"), "objects 키는 없다")
        val hit = requests("redis", "cache")
        val gz = mockMvc.get("/api/schedules/$s/seats") { header("Accept-Encoding", "gzip") }.andReturn().response
        assertEquals("gzip", gz.getHeader("Content-Encoding"))
        assertContentEquals(stored, gz.contentAsByteArray, "Redis의 gzip 바이트를 그대로 낸다")
        assertContentEquals(plain, mapRaw().contentAsByteArray, "gzip을 받지 않으면 푼 JSON")
        assertEquals(hit + 2, requests("redis", "cache"))
        assertEquals(mapOf(a to true), map())
        assertEquals(failures0, failures("get") + failures("put"), "Redis 실패 없음")
    }

    @Test
    fun `읽을 수 없는 값(형식 · 형태 · base64 · 길이 · CRC32 · objects JSON)은 get 실패로 세고 DB로 200`() {
        val (a) = seats(1)
        val now = clock.instant()
        // 이 인스턴스는 gzip 형태 — 형태가 맞는 값으로 길이 · CRC32 · 수치 검사를 본다(형태가 다른 값은 손상이 아닌 미스 — SeatMapBytesRedisFormMismatchTest)
        val g = java.io.ByteArrayOutputStream().also { o -> java.util.zip.GZIPOutputStream(o).use { it.write("[]".toByteArray()) } }.toByteArray()
        val crc = bytesValueCrc("$s 0 $now gzip ${g.size}", g) // 머리 칸이 맞는 값의 무결성 — 각 줄은 한 칸만 틀린다
        val b64 = Base64.getEncoder().encodeToString(g)
        val bad = listOf(
            "x",
            "$s 0 $now !!!",
            "$s 0 $now gzip ${g.size} $crc !!!",
            "$s 0 $now brotli ${g.size} $crc $b64",
            "$s 0 $now gzip ${g.size + 1} $crc $b64",
            "$s 0 $now gzip ${g.size} 0 $b64",
            "$s 0 $now gzip two $crc $b64",
            """{"readAt":"$now","epoch":0,"seats":[]}""",
        )
        for (v in bad) {
            redis.opsForValue().set(key(), v)
            val get0 = failures("get")
            assertEquals(mapOf(a to true), map(), v)
            assertEquals(get0 + 1, failures("get"), v)
        }
    }

    @Test
    fun `Redis 쓰기 실패 — put 실패로 세고 DB로 200 · 다음 GET도 DB`() {
        val (a) = seats(1)
        doThrow(RedisConnectionFailureException("주입: 쓰기 실패")).`when`(seatMapRedis).set(anyString(), anyString(), any(Duration::class.java) ?: Duration.ZERO)
        try {
            val put0 = failures("put")
            val db = requests("redis", "db")
            assertEquals(mapOf(a to true), map())
            assertEquals(mapOf(a to true), map())
            assertEquals(put0 + 2, failures("put"))
            assertEquals(db + 2, requests("redis", "db"))
        } finally {
            Mockito.reset(seatMapRedis)
        }
    }
}

/** G — bytes · Redis가 멈춘 뒤 GET 한 번이 2초 안에 DB로 200 · 실패 지표 */
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES])
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class SeatMapBytesRedisStopTest : SeatMapBytesBase() {
    @Autowired lateinit var appCtx: ApplicationContext

    @Test
    fun `G — Redis 멈춤 뒤 GET 한 번이 2초 안에 200 · gzip도 · 실패 지표`() {
        val (a) = seats(1)
        assertEquals(mapOf(a to true), map(), "준비 — Redis 연결")
        (appCtx.getBean("redisContainer") as GenericContainer<*>).stop()
        clock.advance(Duration.ofSeconds(2))
        val t0 = System.nanoTime()
        val m = map()
        val ms = (System.nanoTime() - t0) / 1_000_000
        assertEquals(mapOf(a to true), m)
        assertTrue(ms < 2_000, "GET 한 번이 2초 안(실제 ${ms}ms)")
        assertTrue(redisFailures("get") >= 1.0)
        assertEquals(mapOf(a to true), objectMapper.readTree(gunzipOnce(gzipRaw().contentAsByteArray)).associate { it.get("seatId").asLong() to it.get("available").asBoolean() })
    }
}

/** loadtest 초기화 × bytes — event: 전체 비움 · redis: 초기화 세대(B · R2-A · R2-B) */
@ActiveProfiles("loadtest")
@TestPropertySource(properties = [MAP_EVENT, FORM_BYTES])
class SeatMapBytesResetEventTest : SeatMapBytesBase() {
    private fun reset(schedules: Int, seats: Int) =
        assertEquals(200, mockMvc.post("/internal/reset?schedules=$schedules&seatsPerSchedule=$seats").andReturn().response.status)

    @Test
    fun `초기화 뒤 — 지워진 회차는 404 · 다시 만든 회차는 새 시드(옛 바이트 없음)`() {
        reset(2, 3)
        assertEquals(mapOf(4L to true, 5L to true, 6L to true), map(2))
        assertEquals(mapOf(4L to true, 5L to true, 6L to true), map(2)) // 캐시
        val r = mockMvc.post("/api/schedules/1/seats/1/hold") { header(USER_ID_HEADER, 100) }.andReturn().response
        assertEquals(201, r.status, r.contentAsString)
        assertEquals(mapOf(1L to false, 2L to true, 3L to true), map(1))
        assertEquals(mapOf(1L to false, 2L to true, 3L to true), map(1)) // 캐시
        reset(1, 3)
        assertEquals(404, mapRaw(2).status, "지워진 회차의 캐시가 남지 않는다")
        assertEquals(404, gzipRaw(2).status)
        assertEquals(mapOf(1L to true, 2L to true, 3L to true), sameBothWays(1), "같은 id로 다시 만든 회차는 새 시드")
    }
}

@ActiveProfiles("loadtest")
@Import(RedisTestcontainersConfiguration::class)
@TestPropertySource(properties = [MAP_REDIS, FORM_BYTES])
class SeatMapBytesResetRedisTest : SeatMapBytesBase() {
    @Autowired lateinit var redis: StringRedisTemplate
    @MockitoSpyBean lateinit var seatMapRedis: SeatMapRedis

    private fun reset() = assertEquals(200, mockMvc.post("/internal/reset?schedules=1&seatsPerSchedule=3").andReturn().response.status)

    private fun holdSeat1() {
        val r = mockMvc.post("/api/schedules/1/seats/1/hold") { header(USER_ID_HEADER, 100) }.andReturn().response
        assertEquals(201, r.status, r.contentAsString)
    }

    private fun epoch(): Long = redis.opsForValue().get(SeatMapView.REDIS_EPOCH_KEY)?.toLong() ?: 0L
    private val key1 = "${SeatMapView.REDIS_BYTES_KEY_PREFIX}1"

    @Test
    fun `B — 초기화 뒤 TTL 안 GET이 새 시드 · 세대 +1 · 적재 값에 세대가 실린다`() {
        reset()
        holdSeat1()
        assertEquals(mapOf(1L to false, 2L to true, 3L to true), map(1))
        val e0 = epoch()
        assertEquals(e0.toString(), redis.opsForValue().get(key1)!!.split(' ')[1])
        reset()
        assertEquals(e0 + 1, epoch())
        assertEquals(mapOf(1L to true, 2L to true, 3L to true), sameBothWays(1), "고정 시계(TTL 안)에서도 새 시드")
        assertEquals((e0 + 1).toString(), redis.opsForValue().get(key1)!!.split(' ')[1])
    }

    @Test
    fun `R2-A — 미스 조회가 DB를 읽은 뒤 초기화가 커밋되면 그 조회의 바이트 적재는 쓰이지 않는다`() {
        reset()
        holdSeat1()
        val reached = CountDownLatch(1)
        val release = CountDownLatch(1)
        SeatMapTestHooks.afterDbRead = { id -> if (id == 1L && Thread.currentThread().name == "r2a-bytes") { reached.countDown(); release.await(30, TimeUnit.SECONDS) } }
        val pool = Executors.newSingleThreadExecutor { Thread(it, "r2a-bytes") }
        val e0 = epoch()
        try {
            val first = pool.submit<Map<Long, Boolean>> { map(1) }
            assertTrue(reached.await(30, TimeUnit.SECONDS))
            reset()
            release.countDown()
            assertEquals(false, first.get(30, TimeUnit.SECONDS)[1L], "멈춘 조회 자신은 초기화 전 맵")
        } finally {
            pool.shutdownNow()
            SeatMapTestHooks.afterDbRead = null
        }
        assertEquals(e0.toString(), redis.opsForValue().get(key1)!!.split(' ')[1], "옛 세대로 적재는 됐다")
        assertEquals(mapOf(1L to true, 2L to true, 3L to true), map(1), "그 적재는 세대가 달라 쓰이지 않는다(TTL 안)")
    }

    @Test
    fun `R2-B — 세대 올림이 실패해도 TTL 안 GET이 옛 바이트를 내지 않는다 · 실패 지표`() {
        reset()
        holdSeat1()
        assertEquals(false, map(1)[1L])
        val clear0 = redisFailures("clear")
        doThrow(RedisConnectionFailureException("주입: 세대 올림 실패")).`when`(seatMapRedis).increment(anyString())
        try {
            reset()
        } finally {
            Mockito.reset(seatMapRedis)
        }
        assertEquals(clear0 + 1, redisFailures("clear"))
        assertEquals(mapOf(1L to true, 2L to true, 3L to true), sameBothWays(1), "Redis를 건너뛰고 DB(새 시드)")
        clock.advance(Duration.ofSeconds(1))
        assertEquals(mapOf(1L to true, 2L to true, 3L to true), map(1), "TTL 뒤에는 Redis를 다시 쓴다")
    }
}
