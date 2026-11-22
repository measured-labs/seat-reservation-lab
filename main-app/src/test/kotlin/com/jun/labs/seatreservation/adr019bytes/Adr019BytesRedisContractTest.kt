package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.RedisTestcontainersConfiguration
import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.adr019.DEFAULT_SEAT_MAP_TTL
import com.jun.labs.seatreservation.adr019.M19_REDIS_FAILURES
import com.jun.labs.seatreservation.adr019.P19_REDIS
import com.jun.labs.seatreservation.support.IntegrationTest
import com.jun.labs.seatreservation.support.PIN_A_OFF
import com.jun.labs.seatreservation.support.PIN_CLEANUP_OFF
import com.jun.labs.seatreservation.support.PIN_C_OFF
import com.jun.labs.seatreservation.support.PIN_FLYWAY_BASE
import com.jun.labs.seatreservation.support.PIN_INC_OFF
import com.jun.labs.seatreservation.support.PIN_METHOD_NONE
import com.jun.labs.seatreservation.support.PIN_SAFETY_OFF
import com.jun.labs.seatreservation.support.PIN_SHAPE_ONE_SHOT
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.context.annotation.Import
import org.springframework.data.redis.core.StringRedisTemplate
import org.springframework.test.annotation.DirtiesContext
import org.testcontainers.containers.GenericContainer
import java.time.Duration
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** redis 공통 — 시험마다 Redis를 비운다(1단계 시험과 같게). */
abstract class Adr019BytesRedisBase : Adr019BytesTtlCacheBase() {
    override val modeValue = "redis"
    override val ttl: Duration = DEFAULT_SEAT_MAP_TTL

    @Autowired lateinit var redis: StringRedisTemplate

    @BeforeEach
    fun flushRedis() {
        redis.connectionFactory!!.connection.use { it.serverCommands().flushDb() }
    }

    @Test
    fun `§1 — redis × bytes도 맵을 Redis에 둔다(GET 뒤 Redis에 키가 생긴다)`() {
        seat()
        assertGet(true, "적재")
        val keys = redis.connectionFactory!!.connection.use { c -> c.keyCommands().keys("*".toByteArray())?.size ?: 0 }
        assertTrue(keys > 0, "redis 모드의 bytes 캐시도 Redis에 담는다(§1 — ttl · redis · event 세 모드에 적용)")
    }
}

/** redis × bytes × 응답 압축 켬 — TTL 기본 1s(키를 주지 않음). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisCompressionOnTest : Adr019BytesRedisBase()

/** redis × bytes × 응답 압축 끔(명시). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
class Adr019BytesRedisCompressionOffTest : Adr019BytesRedisBase()

/*
 * §3 Redis 실패 격리(1단계 S6) — redis × bytes에서 Redis가 멈추면 GET은 DB로 200(지금 상태 · 두 형태 모두 §2 규칙) · `seat.seatmap.redis.failures` 증가.
 * Redis 컨테이너를 멈추므로 이 컨텍스트는 다시 쓰지 않는다(@DirtiesContext). 명령 제한 시간은 1단계 시험과 같은 키로 짧게.
 */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_REDIS, F_BYTES, COMPRESSION_ON, "spring.data.redis.timeout=1s", "spring.data.redis.connect-timeout=1s",
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class, RedisTestcontainersConfiguration::class)
@DirtiesContext(classMode = DirtiesContext.ClassMode.AFTER_CLASS)
class Adr019BytesRedisFailureTest : Adr019BytesBase() {

    @Test
    fun `§3 Redis 실패 — Redis가 멈추면 GET은 DB로 200(지금 상태 · gzip · plain 둘 다 objects와 바이트 같음) · 실패 지표 증가`() {
        val a = seat()
        seat()
        val o1 = primeBoth(why = "Redis 살아 있을 때")

        jdbcTemplate.update("UPDATE product_seat SET status = 'HELD' WHERE id = ?", a) // 캐시(TTL 안 — 고정 시계)와 DB가 갈림
        val o2 = objectsBody(why = "쓰기 뒤")
        assertFalse(o1.contentEquals(o2), "자기 점검 — 캐시와 DB가 갈렸다")
        (appCtx.getBean("redisContainer") as GenericContainer<*>).stop()

        val failures0 = redisFailures()
        val get0 = redisFailures("get")
        val db0 = requests("db")
        assertGet(true, "Redis 멈춤 gzip 1", expected = o2)
        assertGet(false, "Redis 멈춤 plain 2", expected = o2)
        assertGet(true, "Redis 멈춤 gzip 3", expected = o2)
        assertTrue(redisFailures("get") >= get0 + 3, "$M19_REDIS_FAILURES{op=get} — Redis 읽기 실패마다 +1: ${redisFailures("get")} (전 $get0)")
        assertTrue(redisFailures() > failures0, "$M19_REDIS_FAILURES 합이 늘었다")
        assertEquals(db0 + 3, requests("db"), "Redis 실패 때는 DB에서 답했다(source=db)")
    }
}
