package com.jun.labs.seatreservation.api

import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapView
import org.springframework.context.annotation.Profile
import org.springframework.http.HttpHeaders
import org.springframework.http.MediaType
import org.springframework.http.ResponseEntity
import org.springframework.web.HttpMediaTypeNotAcceptableException
import org.springframework.web.accept.ContentNegotiationManager
import org.springframework.web.bind.annotation.GetMapping
import org.springframework.web.bind.annotation.PathVariable
import org.springframework.web.bind.annotation.RequestHeader
import org.springframework.web.bind.annotation.RestController
import org.springframework.web.context.request.NativeWebRequest

/**
 * ADR-014 좌석 맵(§설계-3.3 · Q11) — 페이지 없음(회차당 1만 석) · 보이는 상태만. 모든 만료 방식에서 연다.
 * ADR-019: 좌석마다 `available`(지금 고를 수 있나) · 조회 방식은 `seat.seat-map.mode`([SeatMapView]).
 * 캐시 형태 bytes([SeatMapView.servesBytes])면 캐시에 담긴 응답 바이트(`seat.seat-map.bytes-encoding` 형태 하나)를 낸다:
 * - gzip을 담았고 요청이 gzip을 받으면 그 바이트에 `Content-Encoding: gzip` — 서버 응답 압축이 다시 걸리지 않는다(Tomcat은 Content-Encoding이 이미 gzip인 응답을 압축하지 않는다)
 * - gzip을 담았고 요청이 gzip을 받지 않으면 풀어서 JSON(Tomcat도 gzip을 받지 않는 요청은 압축하지 않는다)
 * - identity를 담았으면 JSON — 압축은 서버 응답 압축 설정을 따른다(켜져 있고 요청이 gzip을 받으면 Tomcat이 압축 · 꺼져 있으면 JSON 그대로)
 * Accept 협상은 objects와 같다 — JSON을 받지 않는 요청은 맵을 읽은 뒤 406(objects도 반환값을 쓸 때 협상한다). objects(기본)는 지금 그대로 좌석 목록을 직렬화한다.
 */
@RestController
// F(reconciler 프로필 — 대조 전용 프로세스)는 업무 요청을 받지 않는다(코드 루프 1 L1-5)
@Profile("!reconciler")
class SeatMapController(
    private val seatMap: SeatMapView,
    private val negotiation: ContentNegotiationManager,
) {

    @GetMapping("/api/schedules/{scheduleId}/seats")
    fun seats(
        @PathVariable scheduleId: Long,
        @RequestHeader(HttpHeaders.ACCEPT_ENCODING, required = false) acceptEncoding: String?,
        request: NativeWebRequest,
    ): ResponseEntity<*> {
        if (!seatMap.servesBytes) return ResponseEntity.ok(seatMap.seats(scheduleId))
        val body = seatMap.body(scheduleId)
        // bytes는 Content-Type을 직접 정해 Spring의 협상을 거치지 않는다 — objects와 같은 판정(같은 협상 관리자 · 같은 예외 → 406)을 여기서 한다
        if (negotiation.resolveMediaTypes(request).none { it.isCompatibleWith(MediaType.APPLICATION_JSON) }) {
            throw HttpMediaTypeNotAcceptableException(listOf(MediaType.APPLICATION_JSON))
        }
        val gzip = body.gzipped && acceptsGzip(acceptEncoding)
        return ResponseEntity.ok()
            .contentType(MediaType.APPLICATION_JSON)
            .header(HttpHeaders.VARY, HttpHeaders.ACCEPT_ENCODING)
            .apply { if (gzip) header(HttpHeaders.CONTENT_ENCODING, "gzip") }
            .body(if (gzip) body.bytes else body.json())
    }

    companion object {
        /**
         * `Accept-Encoding`에 gzip이 있나 — Tomcat 응답 압축(CompressionConfig.useCompression)과 같은 판정: 대소문자 무시 · q 값은 보지 않는다 · `*`는 gzip으로 보지 않는다.
         * q를 따로 보면 `gzip;q=0`에 압축 없는 JSON을 내도 압축 켬인 Tomcat이 그것을 다시 gzip한다(objects 응답과도 달라진다).
         */
        internal fun acceptsGzip(header: String?): Boolean =
            header?.split(',')?.any { it.substringBefore(';').trim().equals("gzip", ignoreCase = true) } == true
    }
}
