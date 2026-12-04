package com.jun.labs.seatreservation.service.impl.seatmap

import com.jun.labs.seatreservation.service.SeatMapMode
import com.jun.labs.seatreservation.service.SeatMapProperties
import io.micrometer.core.instrument.MeterRegistry
import org.slf4j.LoggerFactory
import org.springframework.core.Ordered
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.stereotype.Component
import org.springframework.transaction.support.TransactionSynchronization
import org.springframework.transaction.support.TransactionSynchronizationManager

/**
 * ADR-019 좌석 맵 변경 신호(설계-1 · 3) — 좌석 상태를 쓰는 모든 경로가 방향을 가리지 않고 부른다(목록은 adr019impl 쓰기 지점 감시 테스트가 고정한다).
 * 신호는 **커밋 뒤에만** 간다(트랜잭션 동기화 afterCommit · 트랜잭션 밖이면 부른 자리에서 곧바로) — 롤백된 쓰기는 맵을 바꾸지 않는다.
 * 받는 쪽: event 모드면 그 회차 캐시 무효화(SeatMapView 세대 번호 · 좌석 id — ADR-020 patch의 고칠 목록) · 푸시를 켰으면 그 좌석들의 변경 전송(SeatMapPush).
 * 둘 다 아니면(none · ttl · redis — 기본은 event) 아무것도 하지 않는다 — 쓰기 경로에 더하는 일은 불 하나 확인이다(redis는 TTL로만 — 설계-4).
 */
@Component
class SeatMapChanges(
    properties: SeatMapProperties,
    private val view: SeatMapView,
    private val push: SeatMapPush,
    private val jdbc: JdbcTemplate,
    private val meters: MeterRegistry,
) {
    private val invalidates = properties.mode == SeatMapMode.EVENT
    private val pushes = properties.push.enabled
    private val active = invalidates || pushes

    /** 그 회차의 [seatIds] 상태를 이 트랜잭션이 썼다(또는 썼을 수 있다) */
    fun publish(scheduleId: Long, seatIds: Collection<Long>) {
        if (!active || seatIds.isEmpty()) return
        val ids = seatIds.toList()
        afterCommit { deliver(scheduleId, ids) }
    }

    /** 회차를 모르는 경로(C 만료 배치의 좌석 되돌림) — 켜져 있을 때만 좌석의 회차를 읽어 [publish]와 같이 보낸다 */
    fun publishSeats(seatIds: Collection<Long>) {
        if (!active || seatIds.isEmpty()) return
        jdbc.query("SELECT schedule_id, id FROM product_seat WHERE id = ANY(?::bigint[])", { rs, _ -> rs.getLong(1) to rs.getLong(2) }, seatIds.toTypedArray())
            .groupBy({ it.first }, { it.second })
            .forEach { (scheduleId, ids) -> afterCommit { deliver(scheduleId, ids) } }
    }

    /** 회차를 지우고 같은 id로 다시 만드는 경로(loadtest 초기화 — 설계-3 둘째 순서) — 커밋 뒤 캐시 전체를 비우고 푸시 연결을 모두 닫는다(모드와 무관) */
    fun publishAll() {
        afterCommit {
            view.clearAll()
            push.closeAll()
        }
    }

    private fun deliver(scheduleId: Long, seatIds: List<Long>) {
        if (invalidates) view.invalidate(scheduleId, seatIds)
        if (pushes) push.changed(scheduleId, seatIds)
    }

    /**
     * 커밋 뒤 전달. 우리 동기화는 가장 앞 순서로 돈다 — 같은 트랜잭션의 다른 afterCommit 콜백이 던지면 Spring이 뒤 콜백을 부르지 않으므로(신호 누락).
     * 전달 자체의 예외도 밖으로 던지지 않는다(커밋은 이미 끝났다 — 호출자 응답을 바꾸거나 뒤 콜백을 막지 않게): ERROR 로그 + 지표 [SIGNAL_FAILURES_METRIC] +
     * [SeatMapView.signalFailed](ADR-020 patch — 놓친 신호가 있을 수 있으니 다음 재생성은 전체 읽기).
     */
    private fun afterCommit(block: () -> Unit) {
        if (!TransactionSynchronizationManager.isSynchronizationActive()) return guarded(block)
        TransactionSynchronizationManager.registerSynchronization(object : TransactionSynchronization {
            override fun getOrder() = Ordered.HIGHEST_PRECEDENCE
            override fun afterCommit() = guarded(block)
        })
    }

    private fun guarded(block: () -> Unit) {
        try {
            block()
        } catch (e: Exception) {
            meters.counter(SIGNAL_FAILURES_METRIC).increment()
            view.signalFailed()
            log.error("좌석 맵 변경 신호 전달 실패 — event 캐시 · 푸시가 이 변경을 놓쳤을 수 있다", e)
        }
    }

    companion object {
        private val log = LoggerFactory.getLogger(SeatMapChanges::class.java)
        /** 커밋 뒤 신호 전달 실패 수(기대 0) */
        const val SIGNAL_FAILURES_METRIC = "seat.seatmap.signal.failures"
    }
}
