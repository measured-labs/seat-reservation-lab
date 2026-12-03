package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.adr019.P19_TTL
import com.jun.labs.seatreservation.adr019.SEAT_MAP_TTL_KEY
import com.jun.labs.seatreservation.support.IntegrationTest
import com.jun.labs.seatreservation.support.PIN_A_OFF
import com.jun.labs.seatreservation.support.PIN_CLEANUP_OFF
import com.jun.labs.seatreservation.support.PIN_C_OFF
import com.jun.labs.seatreservation.support.PIN_FLYWAY_BASE
import com.jun.labs.seatreservation.support.PIN_INC_OFF
import com.jun.labs.seatreservation.support.PIN_METHOD_NONE
import com.jun.labs.seatreservation.support.PIN_SAFETY_OFF
import com.jun.labs.seatreservation.support.PIN_SHAPE_ONE_SHOT
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.context.annotation.Import
import java.time.Duration

/** ttl × bytes × 응답 압축 켬 — §2 HTTP · §3 TTL. TTL 2s(기본이 아닌 값). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_TTL, "$SEAT_MAP_TTL_KEY=2s", F_BYTES, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesTtlCompressionOnTest : Adr019BytesTtlCacheBase() {
    override val modeValue = "ttl"
    override val ttl: Duration = Duration.ofSeconds(2)
}

/** ttl × bytes(담는 형태 키 없음 = 기본 gzip) × 응답 압축 끔(명시) — §2 '켬 · 끔 둘 다' · gzip 요청에 gzip이 나오면 기본이 gzip이라는 증거(§1 표). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_TTL, "$SEAT_MAP_TTL_KEY=2s", F_BYTES, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesTtlCompressionOffTest : Adr019BytesTtlCacheBase() {
    override val modeValue = "ttl"
    override val ttl: Duration = Duration.ofSeconds(2)
}

/** ttl × bytes × identity를 담음 × 응답 압축 켬 — gzip 요청은 서버 응답 압축이 한 겹(§1 · 재합의 2 Q/A 15). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_TTL, "$SEAT_MAP_TTL_KEY=2s", F_BYTES, E_IDENTITY, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesTtlIdentityCompressionOnTest : Adr019BytesTtlCacheBase() {
    override val modeValue = "ttl"
    override val ttl: Duration = Duration.ofSeconds(2)
}

/** ttl × bytes × identity를 담음 × 응답 압축 끔 — gzip 요청에도 압축 없는 JSON(§1). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_TTL, "$SEAT_MAP_TTL_KEY=2s", F_BYTES, E_IDENTITY, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesTtlIdentityCompressionOffTest : Adr019BytesTtlCacheBase() {
    override val modeValue = "ttl"
    override val ttl: Duration = Duration.ofSeconds(2)
}

/** ttl × bytes × gzip 명시 × 응답 압축 끔 — 명시 gzip도 기본과 같다(§1 표). */
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, P19_TTL, "$SEAT_MAP_TTL_KEY=2s", F_BYTES, E_GZIP, COMPRESSION_OFF,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesTtlExplicitGzipCompressionOffTest : Adr019BytesTtlCacheBase() {
    override val modeValue = "ttl"
    override val ttl: Duration = Duration.ofSeconds(2)
}
