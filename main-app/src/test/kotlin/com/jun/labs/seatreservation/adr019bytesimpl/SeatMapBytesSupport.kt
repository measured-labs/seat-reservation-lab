package com.jun.labs.seatreservation.adr019bytesimpl

import com.jun.labs.seatreservation.domain.ProductSeat
import com.jun.labs.seatreservation.domain.SeatStatus
import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapSeat
import com.jun.labs.seatreservation.support.IntegrationTest
import org.springframework.http.MediaType
import org.springframework.http.converter.json.MappingJackson2HttpMessageConverter
import org.springframework.mock.http.MockHttpOutputMessage
import org.springframework.web.servlet.mvc.method.annotation.RequestMappingHandlerAdapter
import java.util.zip.GZIPInputStream
import kotlin.test.assertFalse

// ADR-019 task 02a 바이트 캐시 구현 시험 공용. 키 이름은 test-contract-bytes.md §1.
const val FORM_BYTES = "seat.seat-map.cache-form=bytes"
const val FORM_OBJECTS = "seat.seat-map.cache-form=objects"
const val ENCODING_IDENTITY = "seat.seat-map.bytes-encoding=identity"
const val ENCODING_GZIP = "seat.seat-map.bytes-encoding=gzip"
const val COMPRESSION_ON = "server.compression.enabled=true"
const val COMPRESSION_OFF = "server.compression.enabled=false"

fun isGzip(b: ByteArray) = b.size >= 2 && b[0] == 0x1f.toByte() && b[1] == 0x8b.toByte()

/** gzip을 한 번 푼다 — 푼 것이 다시 gzip이면(이중 압축) 실패 */
fun gunzipOnce(b: ByteArray): ByteArray {
    val out = GZIPInputStream(b.inputStream()).use { it.readBytes() }
    assertFalse(isGzip(out), "한 번 푼 본문이 다시 gzip이다(이중 압축)")
    return out
}

/**
 * objects 형태가 내는 바이트 — Spring MVC가 objects 응답에 쓰는 바로 그 Jackson 변환기(컨텍스트의 RequestMappingHandlerAdapter)로 좌석 목록을 쓴다.
 * bytes 구현의 직렬화(ObjectMapper.writeValueAsBytes)와 따로 만든 기준이다.
 */
fun objectsBytes(adapter: RequestMappingHandlerAdapter, seats: List<SeatMapSeat>): ByteArray {
    val converter = adapter.messageConverters.filterIsInstance<MappingJackson2HttpMessageConverter>().first()
    val out = MockHttpOutputMessage()
    converter.write(seats, null, MediaType.APPLICATION_JSON, out)
    return out.bodyAsBytes
}

/** 손으로 적은 기준 JSON(1단계 계약 §2 — 필드 다섯 개 · seatId 오름차순) */
fun golden(seats: List<ProductSeat>, available: (ProductSeat) -> Boolean = { it.status == SeatStatus.AVAILABLE }): String =
    seats.sortedBy { it.id }.joinToString(",", "[", "]") {
        """{"seatId":${it.id},"section":"${it.section}","rowNo":${it.rowNo},"seatNo":${it.seatNo},"available":${available(it)}}"""
    }

/** 맵 시험 데이터 — 구역 여러 개(한글 포함) · 상태 섞음 */
fun IntegrationTest.mixedSeats(n: Int): List<ProductSeat> = productSeatRepository.saveAll(
    (1..n).map {
        ProductSeat(
            scheduleId = schedule.id!!, section = listOf("A", "가", "VIP-1")[it % 3], rowNo = it / 30 + 1, seatNo = it,
            status = if (it % 7 == 0) SeatStatus.HELD else if (it % 11 == 0) SeatStatus.RESERVED else SeatStatus.AVAILABLE,
        )
    },
)
