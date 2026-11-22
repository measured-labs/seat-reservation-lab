package com.jun.labs.seatreservation.api

import com.jun.labs.seatreservation.service.impl.seatmap.SeatMapBody
import org.springframework.http.HttpInputMessage
import org.springframework.http.HttpOutputMessage
import org.springframework.http.MediaType
import org.springframework.http.converter.AbstractHttpMessageConverter
import org.springframework.http.converter.HttpMessageNotReadableException
import org.springframework.stereotype.Component

/**
 * 좌석 맵 bytes 응답 본문([SeatMapBody])을 그대로 쓰는 변환기 — 지원 타입을 Jackson 변환기(MappingJackson2HttpMessageConverter)와 같게
 * `application/json`과 `+json` 접미사가 붙은 application 타입 전부로 둔다. 그래서 Spring 협상(406 · Content-Type 선택)이 objects 응답(좌석 목록 — Jackson)과 같다.
 * 쓰기만 한다(요청 본문으로 읽지 않는다). Spring Boot가 HttpMessageConverter 빈을 MVC 변환기 목록에 넣는다.
 */
@Component
class SeatMapBodyConverter : AbstractHttpMessageConverter<SeatMapBody>(MediaType.APPLICATION_JSON, MediaType("application", "*+json")) {
    override fun supports(clazz: Class<*>): Boolean = clazz == SeatMapBody::class.java

    override fun canRead(clazz: Class<*>, mediaType: MediaType?): Boolean = false

    override fun readInternal(clazz: Class<out SeatMapBody>, inputMessage: HttpInputMessage): SeatMapBody =
        throw HttpMessageNotReadableException("좌석 맵 응답 본문은 읽지 않는다", inputMessage)

    override fun getContentLength(t: SeatMapBody, contentType: MediaType?): Long = t.bytes.size.toLong()

    override fun writeInternal(t: SeatMapBody, outputMessage: HttpOutputMessage) = outputMessage.body.write(t.bytes)
}
