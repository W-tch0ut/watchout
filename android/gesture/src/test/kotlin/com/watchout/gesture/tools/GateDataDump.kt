// PC 도구 (#44): 워치 녹화에서 동작 구간을 워치와 똑같이 잘라 문지기 특징 표(CSV)를 만든다. 학습은 tools/gesture_gate/train_gate.py.
// 실행: cd android; .\gradlew :gesture:gateData -Pin=<녹화 폴더> -Pout=<표 파일>
// 녹화 원본은 data/(Git 밖)에 두고, 표에도 원본 값은 없고 특징만 들어간다.
package com.watchout.gesture.tools

import com.watchout.gesture.DtwMatcher
import com.watchout.gesture.Gesture
import com.watchout.gesture.GestureGateFeatures
import com.watchout.gesture.GestureRecording
import com.watchout.gesture.MotionFrame
import com.watchout.gesture.MotionSegmenter
import com.watchout.gesture.SampleRateLimiter
import com.watchout.gesture.SensorSample
import com.watchout.gesture.SessionCsv
import com.watchout.gesture.WearingHand
import java.io.File
import java.util.Locale

/**
 * 녹화 폴더 → 문지기 학습 표.
 *
 * - **제스처 녹화**(`GestureRecording` CSV, 도구 앱 "데이터 모으기"): 한 파일에서 동작 하나를 등록 화면과 같은
 *   [DtwMatcher.extractSegment]로 꺼내 **제스처(1)**로 쓴다. 라벨이 `idle`(일상 동작)이면 **평소 움직임(0)**.
 *   안 잡히면 건너뛴다(개수를 알려 준다).
 * - **연속 기록**(`session__*.csv`, 도구 앱 "연속 기록"): 워치 [SensorStreamer]처럼 가속도마다 최근 자이로를 붙이고
 *   18ms보다 가까운 값은 버린 뒤, 감지 서비스와 같은 [MotionSegmenter]로 자른 구간을 모두 **평소 움직임(0)**으로 쓴다.
 *   그래서 연속 기록 중에는 제스처를 하지 않아야 한다.
 *
 * 표 열: `label,group,file,start_ms` + [GestureGateFeatures.names]. `group`은 성적을 잴 때 같이 떼어 놓을 묶음
 * (제스처는 녹화한 날·제스처, 연속 기록은 파일). 맨 끝에 `# hours <연속 기록 시간>`을 붙인다(1시간에 몇 번 잘못 통과하나 계산용).
 */
object GateDataDump {
    data class Row(val label: Int, val group: String, val file: String, val startMs: Long, val features: DoubleArray)

    /** 제스처 녹화 한 파일 → 구간 하나 (안 잡히면 null) */
    fun fromRecording(name: String, text: String): Row? {
        val rec = GestureRecording.fromCsv(text)
        val seg = DtwMatcher.extractSegment(rec.samples, rec.hand) ?: return null
        // 파일 이름 `<제스처>__yyyyMMdd-HHmmss-SSS.csv` → 묶음 `<제스처>@yyyyMMdd`
        val group = name.substringBefore("__") + "@" + name.substringAfter("__").take(8)
        val label = if (rec.label == Gesture.IDLE) 0 else 1
        return Row(label, group, name, seg.first().timestampMs, GestureGateFeatures.of(seg))
    }

    /** 연속 기록 한 파일 → (구간들, 기록 시간 ms) */
    fun fromSession(name: String, text: String): Pair<List<Row>, Long> {
        val (samples, hand) = sessionSamples(text)
        val segmenter = MotionSegmenter()
        val rows = samples.mapNotNull { s ->
            segmenter.onSample(s.normalizedFor(hand))?.let { seg: List<MotionFrame> ->
                Row(0, name, name, seg.first().timestampMs, GestureGateFeatures.of(seg))
            }
        }
        val span = if (samples.size < 2) 0L else samples.last().timestampMs - samples.first().timestampMs
        return rows to span
    }

    /** 연속 기록 → 워치 감지 서비스가 받는 것과 같은 샘플 (가속도마다 최근 자이로, 18ms 솎기) */
    fun sessionSamples(text: String): Pair<List<SensorSample>, WearingHand> {
        var hand = WearingHand.LEFT
        val gyro = FloatArray(3)
        var haveGyro = false
        val limiter = SampleRateLimiter(MIN_INTERVAL_MS)
        val out = ArrayList<SensorSample>()
        for (line in text.lineSequence()) {
            if (line.startsWith("#")) {
                Regex("hand=(LEFT|RIGHT)").find(line)?.let { hand = WearingHand.valueOf(it.groupValues[1]) }
                continue
            }
            val p = line.trim().split(',')
            if (p.size < 5 || p[0].toLongOrNull() == null) continue
            val t = p[0].toLong()
            when (p[1]) {
                SessionCsv.GYRO -> {
                    for (k in 0..2) gyro[k] = p[2 + k].toFloat()
                    haveGyro = true
                }
                SessionCsv.ACC -> if (haveGyro && limiter.accept(t)) {
                    out += SensorSample(t, p[2].toFloat(), p[3].toFloat(), p[4].toFloat(), gyro[0], gyro[1], gyro[2])
                }
            }
        }
        return out to hand
    }

    /** 표 글자 */
    fun table(rows: List<Row>, sessionMs: Long): String = buildString {
        append("label,group,file,start_ms,").append(GestureGateFeatures.names.joinToString(",")).append('\n')
        for (r in rows) {
            append(r.label).append(',').append(r.group).append(',').append(r.file).append(',').append(r.startMs)
            for (v in r.features) append(',').append(String.format(Locale.ROOT, "%.6g", v))
            append('\n')
        }
        append(String.format(Locale.ROOT, "# hours %.4f\n", sessionMs / 3_600_000.0))
    }

    /** 폴더(하위 폴더 포함)의 CSV를 모두 읽어 표를 만든다. 몇 개 읽었는지 [log]로 알린다 */
    fun run(inDir: File, log: (String) -> Unit): String {
        val rows = ArrayList<Row>()
        var sessionMs = 0L
        var skipped = 0
        var clips = 0
        val files = inDir.walkTopDown().filter { it.isFile && it.name.endsWith(".csv") }.sortedBy { it.path }.toList()
        for (f in files) {
            val text = f.readText()
            val first = text.lineSequence().firstOrNull().orEmpty()
            when {
                first.startsWith("# watchout session") -> {
                    val (r, ms) = fromSession(f.name, text)
                    rows += r
                    sessionMs += ms
                    log("연속 기록 ${f.name}: %.1f분, 구간 %d개".format(ms / 60_000.0, r.size))
                }
                first.startsWith("# label=") -> {
                    clips++
                    fromRecording(f.name, text)?.let { rows += it } ?: skipped++
                }
            }
        }
        log("녹화 ${clips}개 중 ${clips - skipped}개 사용 (${skipped}개는 동작이 안 잡힘), 제스처 ${rows.count { it.label == 1 }}개")
        log("평소 움직임 구간 ${rows.count { it.label == 0 }}개, 연속 기록 %.2f시간".format(sessionMs / 3_600_000.0))
        return table(rows, sessionMs)
    }

    /** 워치 SensorStreamer와 같은 솎기 간격 */
    private const val MIN_INTERVAL_MS = 18L

    @JvmStatic
    fun main(args: Array<String>) {
        require(args.size == 2) { "쓰는 법: GateDataDump <녹화 폴더> <표 파일>" }
        val table = run(File(args[0])) { println(it) }
        File(args[1]).writeText(table)
        println("→ ${args[1]}")
    }
}
