package com.jun.labs.seatreservation.adr019bytes

import com.jun.labs.seatreservation.TestcontainersConfiguration
import com.jun.labs.seatreservation.adr019.P19_EVENT
import com.jun.labs.seatreservation.adr019.parseSeatMap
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
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.SpringBootTest.WebEnvironment.RANDOM_PORT
import org.springframework.context.annotation.Import
import org.springframework.test.context.ActiveProfiles
import org.springframework.test.web.servlet.post
import kotlin.test.assertEquals

/*
 * test-contract-bytes §3 loadtest 초기화의 전체 비움(1단계 S4′ · test-contract §5) — event × bytes에서 `POST /internal/reset` 커밋 뒤
 * 지워진 회차는 404, 다시 만든 회차는 새 시드 바이트(두 형태 모두 — 캐시에 담긴 옛 JSON · gzip이 남지 않는다).
 * 설정 = 1단계 Adr019LoadtestResetInvalidationTest와 같은 키(매수 none · 확정 current) + event + bytes + 압축 켬(실제 포트).
 * 시드 규칙(LoadtestEndpointsTest): 회차 k의 n번째 좌석 id = (k-1)*S + n · 모두 AVAILABLE.
 */
@ActiveProfiles("loadtest")
@SpringBootTest(
    webEnvironment = RANDOM_PORT,
    properties = [
        B_SCHED_OFF, B_COMP_SCHED_OFF, PIN_A_OFF, PIN_C_OFF, PIN_CLEANUP_OFF, PIN_INC_OFF, PIN_METHOD_NONE, PIN_SAFETY_OFF, PIN_SHAPE_ONE_SHOT,
        PIN_FLYWAY_BASE, "seat.hold.limit-strategy=none", "seat.confirm.mode=current", P19_EVENT, F_BYTES, COMPRESSION_ON,
    ],
)
@Import(TestcontainersConfiguration::class, IntegrationTest.ClockConfig::class)
class Adr019BytesLoadtestResetTest : Adr019BytesBase() {

    private fun reset(schedules: Int, seats: Int) =
        mockMvc.post("/internal/reset?schedules=$schedules&seatsPerSchedule=$seats").andExpect { status { isOk() } }

    @Test
    fun `§3 초기화 — 지워진 회차는 404(두 형태) · 다시 만든 회차는 새 시드 바이트(두 형태 — 옛 바이트 · 옛 HELD가 남지 않는다)`() {
        reset(2, 10)
        primeBoth(2, "회차 2 적재")
        holdOk(1, 100, scheduleId = 1)
        val old1 = primeBoth(1, "회차 1 적재(좌석 1 HELD)")
        assertEquals((1L..10L).associate { it to (it != 1L) }, parseSeatMap(objectMapper, String(old1, Charsets.UTF_8)).associate { it.seatId to it.available })

        reset(1, 5)
        assertNotFound(getMap(2, gzip = true), "지워진 회차 gzip")
        assertNotFound(getMap(2, gzip = false), "지워진 회차 plain")
        val fresh = objectsBody(1, "초기화 뒤 회차 1 기준")
        assertEquals(
            (1L..5L).associateWith { true },
            parseSeatMap(objectMapper, String(fresh, Charsets.UTF_8)).associate { it.seatId to it.available },
            "자기 점검 — 새 시드 5석 모두 빈자리",
        )
        assertGet(true, "초기화 뒤 회차 1 gzip", 1, fresh)
        assertGet(false, "초기화 뒤 회차 1 plain", 1, fresh)
    }
}
