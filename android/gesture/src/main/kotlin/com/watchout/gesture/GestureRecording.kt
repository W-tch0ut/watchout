// 학습용 제스처 녹화 한 번(GestureRecording)과 그 CSV 파일 형식 (#41, CLAUDE.md "제스처 데이터").
// CSV 쓰기·읽기, 파일 이름 `<제스처id>__yyyyMMdd-HHmmss-SSS.csv` 만들기·읽기.
package com.watchout.gesture

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * 학습용으로 녹화한 제스처 한 번.
 *
 * CSV 형식 (CLAUDE.md "제스처 데이터"):
 * ```
 * # label=push,hand=LEFT,rate_hz=50,started_at=2026-11-27T10:15:30.120+09:00
 * timestamp_ms,ax,ay,az,gx,gy,gz
 * 0,0.01234,0.10000,9.81000,0.00100,0.00000,0.00200
 * ```
 * - 첫 줄은 `#`로 시작하는 정보 줄이다. pandas에서는 `pd.read_csv(path, comment="#")`로 읽는다.
 * - timestamp_ms는 녹화 시작 시점을 0으로 한 상대 시간이다.
 * - 센서 값은 착용 손 보정 **전** 원본이다. 보정은 학습 코드에서 hand 값을 보고 한다.
 */
data class GestureRecording(
    val label: Gesture,
    val hand: WearingHand,
    val startedAtEpochMs: Long,
    val samples: List<SensorSample>,
    val rateHz: Int = 50,
) {
    // ── 저장 ──

    /** 녹화를 CSV 글자로 만든다 (위 형식) */
    fun toCsv(): String = buildString {
        val startedAt = DateTimeFormatter.ISO_OFFSET_DATE_TIME
            .format(Instant.ofEpochMilli(startedAtEpochMs).atZone(ZoneId.systemDefault()))
        append("# label=${label.id},hand=${hand.name},rate_hz=$rateHz,started_at=$startedAt\n")
        append(HEADER).append('\n')
        val t0 = samples.firstOrNull()?.timestampMs ?: 0L
        for (s in samples) {
            append(s.timestampMs - t0)
            for (v in floatArrayOf(s.ax, s.ay, s.az, s.gx, s.gy, s.gz)) {
                append(',').append(String.format(Locale.ROOT, "%.5f", v))
            }
            append('\n')
        }
    }

    /** 예) `push__20261127-101530-120.csv` — 라벨이 파일 이름 앞에 있어서 정렬·집계가 쉽다. */
    fun fileName(): String {
        val stamp = DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss-SSS")
            .format(Instant.ofEpochMilli(startedAtEpochMs).atZone(ZoneId.systemDefault()))
        return "${label.id}__$stamp.csv"
    }

    companion object {
        /** CSV 헤더 줄 */
        const val HEADER = "timestamp_ms,ax,ay,az,gx,gy,gz"

        // ── 읽기 ──

        /**
         * [toCsv]로 저장한 내용을 다시 읽는다. PC에서 녹화 파일을 분석하거나 학습할 때 쓴다.
         * 시간은 녹화 시작 기준 상대값이라 [startedAtEpochMs]는 0으로 둔다.
         */
        fun fromCsv(text: String): GestureRecording {
            val lines = text.lineSequence().map { it.trim() }.filter { it.isNotEmpty() }.toList()
            val info = lines.firstOrNull { it.startsWith("#") }
                ?.removePrefix("#")?.split(',')
                ?.associate { it.substringBefore('=').trim() to it.substringAfter('=').trim() }
                .orEmpty()
            val samples = lines
                .filterNot { it.startsWith("#") || it == HEADER }
                .map { line ->
                    val v = line.split(',')
                    SensorSample(
                        v[0].toLong(),
                        v[1].toFloat(), v[2].toFloat(), v[3].toFloat(),
                        v[4].toFloat(), v[5].toFloat(), v[6].toFloat(),
                    )
                }
            return GestureRecording(
                label = Gesture.fromId(info["label"] ?: Gesture.IDLE.id),
                hand = WearingHand.valueOf(info["hand"] ?: WearingHand.LEFT.name),
                startedAtEpochMs = 0,
                samples = samples,
                rateHz = info["rate_hz"]?.toIntOrNull() ?: 50,
            )
        }

        /** 파일 이름에서 라벨을 읽는다. 형식이 다르면 null */
        fun labelFromFileName(name: String): Gesture? {
            val id = name.substringBefore("__", missingDelimiterValue = "")
            return Gesture.entries.firstOrNull { it.id == id }
        }
    }
}
