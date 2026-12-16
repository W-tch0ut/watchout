// "내 제스처"를 DTW(동적 시간 정렬) 거리로 알아듣는다 (#44 전 단계, #141). 모양 만들기, 등록, 비교, 녹화에서 구간 꺼내기.
// 기준 거리 상한("가만히 있음"), 화면 볼 때만 넓히기(SCREEN_ON_SLACK)는 CLAUDE.md "제스처 데이터"와 같아야 한다.
// 등록한 제스처의 모양(CustomGesture·CustomMatch)은 CustomGestures.kt.
package com.watchout.gesture

import kotlin.math.abs
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * 몇 번만 시연해도 알아듣는 "내 제스처" 인식기 (DTW: 동적 시간 정렬).
 *
 * - 학습이 필요 없다. 등록한 동작 모양(템플릿)과 새 동작이 얼마나 닮았는지 거리를 잰다.
 * - DTW는 빠르게 하든 천천히 하든 시간 축을 늘였다 줄였다 맞춰서 비교한다.
 * - 학습 모델은 이 앞에서 "제스처냐 평소 움직임이냐"만 가르는 문지기([GestureGate], #44)로 쓴다.
 *
 * 동작 구간은 [MotionSegmenter]가 자른 프레임(중력을 뺀 가속도 + 자이로 + 심박 광센서 변화)을 쓴다.
 *
 * 심박 광센서(PPG): 손가락을 까딱하거나 주먹을 쥐면 손목 힘줄이 움직여 광센서 값이 크게 바뀐다
 * (실측: 주먹 쥐기 변화폭 약 12000, 핀치 약 2500 — docs/samsung-gesture-collect.md).
 * 손목은 비슷하게 움직여도 손가락 모양이 다른 동작을 가를 수 있게 7번째 채널로 넣었다.
 * 6채널(예전) 모양과 비교할 때는 앞 6채널만 비교한다.
 */
object DtwMatcher {
    // ── 설정값 ──

    /** 동작 하나를 이 길이로 늘이거나 줄여서 비교한다 (약 0.8초 × 50Hz 정도) */
    const val LENGTH = 40
    const val CHANNELS = 7
    private const val MOTION_CHANNELS = 6

    /** DTW에서 시간 어긋남을 허용하는 폭 (프레임) */
    private const val BAND = 8

    /** 가속도(m/s²)와 자이로(rad/s)의 크기 차이를 맞추는 배율 */
    private const val LINEAR_SCALE = 0.3f

    /** 심박 광센서 변화를 자이로(rad/s)와 비슷한 크기로 맞추는 배율. 주먹 쥐기(약 12000) → 4 */
    const val PPG_SCALE = 1f / 3000f

    /** 등록할 때 정하는 기준 거리의 배율과 최솟값 */
    private const val THRESHOLD_FACTOR = 1.5f
    private const val MIN_THRESHOLD = 0.6f

    /**
     * 기준 거리는 "가만히 있음"까지 거리의 이 비율을 넘지 않는다.
     * 시연이 들쭉날쭉하면 기준 거리가 넓어지는데, 너무 넓으면 거의 안 움직여도(타자 치기 등)
     * 기준 안에 들어와 버린다. 그래서 "안 움직인 것"과는 확실히 떨어져 있게 상한을 둔다.
     */
    const val STILL_RATIO = 0.75f

    /**
     * "화면 볼 때만"(손목을 들어 화면이 켜졌을 때만 비교)일 때 기준 거리를 넓히는 배율 (#141).
     * 2026-12-07 시험 워치: 기준 4.7~4.9에 진짜 시도가 5.1~6.5로 아깝게 많이 빠졌다
     */
    const val SCREEN_ON_SLACK = 1.4f

    /** 넓혀도 기준 거리는 "가만히 있음"까지 거리의 이 비율을 넘지 않는다 */
    const val SLACK_STILL_LIMIT = 0.95f

    /** 새 동작의 세기(최대 회전 속도, 평균 움직임)가 시연 중 가장 약한 것의 이 비율은 넘어야 비교한다 */
    const val MIN_ENERGY_RATIO = 0.4f

    /**
     * 시연 하나의 세기(가장 빠른 회전, 평균 움직임)가 시연들 가운데값의 이 비율보다 작으면 "약한 시연"으로 본다.
     * 2026-12-15 R935N: 12번 중 첫 번째만 회전 3.3rad/s(나머지 8.0~16.2, 가운데값 약 12)로 거의 안 움직였는데,
     * 기준 거리 상한이 가장 약한 시연에 맞춰져 2.65로 묶여 실제 손짓(3.1~3.7)이 늘 빠졌다. 보통 시연은 가운데값의 0.67배 이상
     */
    const val WEAK_RATIO = 0.5f

    /** 광센서를 넣어 시연끼리 거리가 이 배수를 넘게 벌어지면 그 제스처는 광센서를 안 쓴다 ([ppgHelps]) */
    const val PPG_NOISE_LIMIT = 1.3f

    /** 녹화 바로 앞 이 시간은 warmup에 넣지 않는다 ([extract]) */
    private const val WARMUP_GAP_MS = 500L

    // ── 모양 만들기와 DTW 거리 ──

    /** 동작 구간을 비교용 모양(길이 [LENGTH] × 7채널)으로 바꾼다 */
    fun shape(frames: List<MotionFrame>): FloatArray {
        require(frames.size >= 2) { "프레임이 너무 적어요" }
        val raw = frames.map {
            floatArrayOf(
                it.lx * LINEAR_SCALE, it.ly * LINEAR_SCALE, it.lz * LINEAR_SCALE,
                it.gx, it.gy, it.gz,
                it.ppg * PPG_SCALE,
            )
        }
        val out = FloatArray(LENGTH * CHANNELS)
        for (k in 0 until LENGTH) {
            val pos = k * (raw.size - 1).toFloat() / (LENGTH - 1)
            val i = pos.toInt().coerceAtMost(raw.size - 2)
            val f = pos - i
            for (c in 0 until CHANNELS) {
                out[k * CHANNELS + c] = raw[i][c] * (1 - f) + raw[i + 1][c] * f
            }
        }
        return out
    }

    /** 두 모양 사이의 DTW 거리 (프레임당 평균 거리) */
    fun distance(a: FloatArray, b: FloatArray, usePpg: Boolean = true): Float {
        val n = LENGTH
        // 예전(6채널) 모양과 비교하거나 광센서를 안 쓰면 움직임 6채널만 본다
        val channels = if (usePpg) minOf(channelsOf(a), channelsOf(b)) else MOTION_CHANNELS
        val inf = Float.MAX_VALUE / 4
        var prev = FloatArray(n + 1) { inf }
        var cur = FloatArray(n + 1) { inf }
        prev[0] = 0f
        for (i in 1..n) {
            cur.fill(inf)
            val from = max(1, i - BAND)
            val to = min(n, i + BAND)
            for (j in from..to) {
                val cost = frameDistance(a, i - 1, b, j - 1, channels)
                cur[j] = cost + min(prev[j], min(cur[j - 1], prev[j - 1]))
            }
            val t = prev; prev = cur; cur = t
        }
        return prev[n] / n
    }

    /** 모양 하나의 채널 수 (예전 6, 지금 7) */
    fun channelsOf(shape: FloatArray): Int = shape.size / LENGTH

    /**
     * 새 동작과 제스처의 시연들 중 가장 가까운 거리. 시연이 **모두** 광센서 값이 없으면(등록할 때 광센서가 안 들어옴)
     * 움직임 6채널만 비교한다. 2026-12-15 R935N: 광센서 없이 등록한 "부르기"에 재부팅 뒤 광센서가 들어오자
     * 같은 손짓이 3.9~4.2 → 6~10으로 멀어져 거의 안 잡혔다. 시연 하나만 보면 손가락을 안 움직인 녹화(광센서 변화 0)와
     * 구분이 안 되므로 제스처 전체로 정한다
     */
    fun nearest(shape: FloatArray, g: CustomGesture): Float = g.templates.minOf { distance(shape, it, g.usePpg) }

    /**
     * 시연들을 비교할 때 심박 광센서도 쓸지. 시연이 모두 광센서 값이 없으면 안 쓴다.
     * 광센서를 넣었을 때 시연끼리 평균 거리가 움직임만일 때의 [PPG_NOISE_LIMIT]배를 넘으면 광센서가 잡음이라 안 쓴다.
     * 2026-12-15 R935N(꽉 차고 등록): "부르기" 3.43 → 3.97(+16%)이라 쓰고, 손을 뻗었다 당기는 "가져와" 3.67 → 6.55(+78%)는
     * 팔 근육 때문에 광센서가 시연마다 4~10으로 들쭉날쭉해 안 쓴다. 손가락 제스처처럼 광센서가 고르면 그대로 쓴다
     */
    fun ppgHelps(templates: List<FloatArray>): Boolean {
        if (templates.none { hasPpg(it) }) return false
        if (templates.size < 2) return true
        var withPpg = 0f
        var motionOnly = 0f
        for (i in templates.indices) for (j in i + 1 until templates.size) {
            withPpg += distance(templates[i], templates[j], usePpg = true)
            motionOnly += distance(templates[i], templates[j], usePpg = false)
        }
        return withPpg <= PPG_NOISE_LIMIT * motionOnly
    }

    /** 심박 광센서 채널에 값이 하나라도 있나 (6채널 옛 모양, 광센서가 안 들어온 녹화는 false) */
    fun hasPpg(shape: FloatArray): Boolean {
        val c = channelsOf(shape)
        if (c <= MOTION_CHANNELS) return false
        return (0 until LENGTH).any { shape[it * c + MOTION_CHANNELS] != 0f }
    }

    /** 프레임 하나의 거리. [channels]는 앞에서부터 비교할 채널 수 (예전 6채널 모양·광센서 없는 모양과는 앞 6채널만) */
    private fun frameDistance(a: FloatArray, i: Int, b: FloatArray, j: Int, channels: Int): Float {
        val ca = channelsOf(a)
        val cb = channelsOf(b)
        var sum = 0f
        for (c in 0 until channels) {
            val d = a[i * ca + c] - b[j * cb + c]
            sum += d * d
        }
        return sqrt(sum)
    }

    // ── 등록과 비교 (공개 API) ──

    /**
     * 시연 여러 개로 제스처를 만든다.
     * 기준 거리 = (시연끼리 서로 가장 가까운 거리 중 가장 먼 값) × 1.5
     * 시연끼리 들쭉날쭉하면 기준이 넓어지고, 일정하면 좁아진다.
     * 다른 시연보다 훨씬 약한 시연([weakDemos])은 뺀다.
     *
     * @param metas 시연마다 시작 자세·길이 ([demos]와 같은 순서, #291). 하나라도 모르면(null) 자세·길이 확인 없이 만든다
     */
    fun register(
        id: String,
        name: String,
        command: CarCommand,
        demos: List<FloatArray>,
        metas: List<MotionMeta?> = emptyList(),
    ): CustomGesture {
        require(demos.size >= 2) { "두 번 이상 시연해야 해요" }
        // 약한 시연은 빼고 만든다 (기준 거리 상한이 가장 약한 시연에 맞춰져 너무 좁아지지 않게). 둘은 남긴다
        val weak = weakDemos(demos)
        val keep = if (demos.size - weak.size >= 2) demos.indices.filter { it !in weak } else demos.indices.toList()
        val shapes = keep.map { demos[it] }
        val keptMetas = if (metas.size == demos.size && metas.all { it != null }) keep.map { metas[it]!! } else emptyList()
        // 비교할 때와 같은 채널로 기준을 정한다 (광센서가 잡음이면 빼고)
        val usePpg = ppgHelps(shapes)
        val nearest = shapes.indices.map { i ->
            shapes.indices.filter { it != i }.minOf { j -> distance(shapes[i], shapes[j], usePpg) }
        }
        val threshold = max(MIN_THRESHOLD, nearest.max() * THRESHOLD_FACTOR)
        return CustomGesture(id, name, command, shapes, min(threshold, stillCap(shapes, usePpg)), keptMetas)
    }

    /**
     * 가장 닮은 제스처. 어느 제스처의 기준 거리 안에도 안 들어오면 null.
     *
     * 오인식을 막는 세 가지 검사를 거친다.
     * 1. 세기: 새 동작이 시연보다 훨씬 약하면(타자, 손목 살짝 돌림) 비교하지 않는다.
     * 2. 시작 자세·길이: 시연들과 손목 자세가 많이 다르거나 길이가 많이 다르면 비교하지 않는다 ([GestureFit], #291).
     * 3. 기준 거리 상한: 예전에 저장된 넓은 기준 거리도 [effectiveThreshold]로 줄여서 쓴다.
     *
     * @param slack 기준 거리를 이만큼 넓힌다. 화면을 볼 때만 비교하면 평소 손짓이 들어올 일이 적어서
     *   [SCREEN_ON_SLACK]을 쓴다 (#141). 그래도 "가만히 있음"까지 거리보다는 늘 가깝게 둔다.
     * @param meta 새 동작의 시작 자세·길이 ([MotionMeta.of]). null이면 2번을 건너뛴다
     */
    fun match(shape: FloatArray, gestures: List<CustomGesture>, slack: Float = 1f, meta: MotionMeta? = null): CustomMatch? =
        gestures
            .filter { isStrongEnough(shape, it) && GestureFit.misfit(meta, it) == null }
            .map { g -> CustomMatch(g, nearest(shape, g)) }
            .filter { it.distance <= effectiveThreshold(it.gesture, slack) }
            .minByOrNull { it.distance / effectiveThreshold(it.gesture, slack) }

    /**
     * 제스처마다 거리/기준과 그 이유를 가까운(거리/기준이 작은) 순서로 늘어놓는다. 기준을 맞출 때(개발자 모드) 쓴다.
     * 예) "부르기 2.8/3.3 ✓ · 가져와 4.1/3.7 · 이리 와 2.1/3.0 자세 52°/35° · 재롱 1 약함". 전에는 가장 가까운 하나만 보여 줘서, 기준이 아주 넓은 제스처가
     * 늘 뽑혀 다른 제스처가 얼마나 가까웠는지 안 보였다 (2026-12-15 R935N: 재롱 1 기준 13.1)
     */
    fun explain(shape: FloatArray, gestures: List<CustomGesture>, slack: Float = 1f, meta: MotionMeta? = null): String? {
        if (gestures.isEmpty()) return null
        return gestures
            .map { g ->
                if (!isStrongEnough(shape, g)) return@map Float.MAX_VALUE to "${g.name} 약함"
                // 자세·길이가 안 맞으면 거리도 같이 보여 준다 (기준을 맞출 때 "자세만 아니면 맞았나"를 보려고)
                GestureFit.misfit(meta, g)?.let { why ->
                    val d = nearest(shape, g)
                    return@map Float.MAX_VALUE / 2 to "${g.name} %.1f/%.1f %s".format(d, effectiveThreshold(g, slack), why)
                }
                val d = nearest(shape, g)
                val t = effectiveThreshold(g, slack)
                d / t to "${g.name} %.1f/%.1f%s".format(d, t, if (d <= t) " ✓" else "")
            }
            .sortedBy { it.first }
            .joinToString(" · ") { it.second }
    }

    /**
     * 실제로 쓰는 기준 거리: 저장된 값과 "가만히 있음" 상한 중 작은 값에 [slack]을 곱한 것.
     * 넓혀도 "가만히 있음"까지 거리의 [SLACK_STILL_LIMIT]은 넘지 않는다 (안 움직였는데 알아듣지 않게).
     */
    fun effectiveThreshold(g: CustomGesture, slack: Float = 1f): Float {
        val base = min(g.threshold, stillCap(g.templates, g.usePpg))
        if (slack <= 1f) return base
        return min(base * slack, SLACK_STILL_LIMIT * g.templates.minOf { stillDistance(it, g.usePpg) })
    }

    // ── 모양의 세기 ──

    /**
     * 다른 시연보다 훨씬 약한 시연의 번호들. 가장 빠른 회전이나 평균 움직임이 시연들 가운데값의 [WEAK_RATIO]보다 작은 것.
     * 가운데값을 믿을 수 있게 시연이 3개 이상일 때만 고른다. 손가락만 까딱하는 제스처처럼 모두 약하면 아무것도 안 고른다
     */
    fun weakDemos(shapes: List<FloatArray>): Set<Int> {
        if (shapes.size < 3) return emptySet()
        val gyroMid = median(shapes.map { peakGyro(it) })
        val stillMid = median(shapes.map { stillDistance(it) })
        return shapes.indices.filter { i ->
            peakGyro(shapes[i]) < WEAK_RATIO * gyroMid || stillDistance(shapes[i]) < WEAK_RATIO * stillMid
        }.toSet()
    }

    /** 새 시연이 이미 한 시연들보다 훨씬 약한가 (등록 중 "다시 해 주세요"). 앞 시연이 2개 이상일 때만 본다 */
    fun isWeakDemo(shape: FloatArray, earlier: List<FloatArray>): Boolean =
        earlier.size >= 2 && earlier.size in weakDemos(earlier + listOf(shape))

    private fun median(v: List<Float>): Float {
        val s = v.sorted()
        return if (s.size % 2 == 1) s[s.size / 2] else (s[s.size / 2 - 1] + s[s.size / 2]) / 2
    }

    /** 모양이 "가만히 있음"(모든 값 0)에서 떨어진 거리 = 프레임마다 크기의 평균. [usePpg]가 false면 움직임 6채널만 */
    fun stillDistance(shape: FloatArray, usePpg: Boolean = true): Float {
        var sum = 0f
        val until = if (usePpg) channelsOf(shape) else MOTION_CHANNELS
        for (k in 0 until LENGTH) sum += frameNorm(shape, k, 0, until)
        return sum / LENGTH
    }

    /** 가장 빠르게 돌린 순간의 회전 속도 (rad/s) */
    fun peakGyro(shape: FloatArray): Float = (0 until LENGTH).maxOf { frameNorm(shape, it, 3, MOTION_CHANNELS) }

    /** 심박 광센서가 가장 크게 변한 정도 (배율 적용 뒤). 6채널 모양이면 0. 개발자 모드 로그용 */
    fun peakPpg(shape: FloatArray): Float {
        val c = channelsOf(shape)
        if (c <= MOTION_CHANNELS) return 0f
        return (0 until LENGTH).maxOf { abs(shape[it * c + MOTION_CHANNELS]) }
    }

    private fun stillCap(templates: List<FloatArray>, usePpg: Boolean): Float =
        STILL_RATIO * templates.minOf { stillDistance(it, usePpg) }

    private fun isStrongEnough(shape: FloatArray, g: CustomGesture): Boolean =
        peakGyro(shape) >= MIN_ENERGY_RATIO * g.templates.minOf { peakGyro(it) } &&
            stillDistance(shape, g.usePpg) >= MIN_ENERGY_RATIO * g.templates.minOf { stillDistance(it, g.usePpg) }

    /** 프레임 [k]의 [from]~[until] 채널 크기. 기본은 모든 채널, (3, 6)이면 자이로만 */
    private fun frameNorm(shape: FloatArray, k: Int, from: Int, until: Int = channelsOf(shape)): Float {
        val c = channelsOf(shape)
        var sum = 0f
        for (ch in from until until) {
            val v = shape[k * c + ch]
            sum += v * v
        }
        return sqrt(sum)
    }

    // ── 녹화에서 동작 구간 꺼내기 (등록 화면) ──

    /**
     * 녹화 한 번(약 2.5초)에서 동작 구간을 찾는다. 여러 개면 가장 크게 움직인 구간.
     * 녹화가 동작 중에 끝났을 수 있어서, 마지막 값을 0.5초 더 넣어 마무리한다.
     *
     * @param warmup 녹화 직전(카운트다운 동안) 값. 중력·심박 광센서 기준선과 맥박 크기를 미리 재는 데만 쓰고,
     *   여기서 잡힌 동작은 버린다. 손가락만 까딱하는 동작은 맥박 크기를 알아야 잡을 수 있기 때문이다.
     */
    fun extractSegment(
        samples: List<SensorSample>,
        hand: WearingHand,
        warmup: List<SensorSample> = emptyList(),
        config: SegmenterConfig = SegmenterConfig(),
    ): List<MotionFrame>? {
        if (samples.isEmpty()) return null
        return extract(samples, hand, warmup, config).first
    }

    /**
     * 동작이 안 잡혔을 때 이유를 사람이 읽을 수 있게 알려준다 (등록 화면용).
     * 예) "회전 0.9/1.5 · 광 900/2400", "2초 넘게 움직였어요"
     */
    fun whyNoSegment(
        samples: List<SensorSample>,
        hand: WearingHand,
        warmup: List<SensorSample> = emptyList(),
        config: SegmenterConfig = SegmenterConfig(),
    ): String {
        if (samples.isEmpty()) return "센서 값이 없어요"
        val st = extract(samples, hand, warmup, config).second
        val c = config
        return when {
            st.tooLong > 0 -> "2초 넘게 움직였어요. 한 번만 짧게 해 주세요"
            st.tooShort > 0 -> "너무 짧아요(0.15초 미만)"
            else -> buildString {
                append("회전 %.1f/%.1f".format(st.maxGyro, c.startGyro))
                append(" · 가속 %.1f/%.1f".format(st.maxLinear, c.startLinear))
                append(if (st.ppgStart > 0f) " · 광 %.0f/%.0f".format(st.maxPpgChange, st.ppgStart) else " · 광 없음")
            }
        }
    }

    private fun extract(
        samples: List<SensorSample>,
        hand: WearingHand,
        warmup: List<SensorSample>,
        config: SegmenterConfig,
    ): Pair<List<MotionFrame>?, SegmentStats> {
        val segmenter = MotionSegmenter(config)
        // 녹화 시작에 걸친 동작이 warmup 쪽에서 끝나 버리지 않게, 녹화 바로 앞 0.5초는 넣지 않는다
        val start = samples.first().timestampMs
        warmup.filter { it.timestampMs < start - WARMUP_GAP_MS }.forEach { segmenter.onSample(it.normalizedFor(hand)) }
        segmenter.resetStats(keepPpgStart = segmenter.stats.ppgStart) // 요약은 녹화 부분만
        val last = samples.last()
        val padded = samples + (1..25).map { last.copy(timestampMs = last.timestampMs + it * 20L) }
        val seg = padded
            .mapNotNull { segmenter.onSample(it.normalizedFor(hand)) }
            // 손가락만 까딱한 동작은 회전이 거의 없으므로 심박 광센서 변화도 같이 센다
            .maxByOrNull { seg -> seg.sumOf { (abs(it.gx) + abs(it.gy) + abs(it.gz) + abs(it.ppg) * PPG_SCALE).toDouble() } }
        return seg to segmenter.stats
    }
}
