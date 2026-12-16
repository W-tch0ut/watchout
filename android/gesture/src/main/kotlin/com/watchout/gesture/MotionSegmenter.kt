// 연속된 센서 값에서 제스처 하나에 해당하는 동작 구간을 잘라낸다 (중력 빼기 → 시작·끝 잡기 → 길이 검사).
// MotionFrame(중력 뺀 프레임), SegmenterConfig(기준값), SegmentStats(안 잡힌 이유 요약), MotionSegmenter.
// 규칙 인식기(GestureRecognizer.kt)와 "내 제스처"(CustomGestures.kt)가 같이 쓴다.
package com.watchout.gesture

import kotlin.math.abs
import kotlin.math.sqrt

/**
 * 중력을 뺀 가속도(lx, ly, lz)와 자이로(gx, gy, gz) 한 프레임.
 * [ppg]는 심박 광센서 값이 평소(기준선)보다 얼마나 변했는지. 광센서가 없으면 0.
 * [downX]·[downY]·[downZ]는 그때 추정한 중력(m/s², 동작 중에는 시작할 때 값으로 고정). 손목 자세를 보려고 쓴다(#291).
 * 모르면 0(직접 만든 프레임).
 */
data class MotionFrame(
    val timestampMs: Long,
    val lx: Float,
    val ly: Float,
    val lz: Float,
    val gx: Float,
    val gy: Float,
    val gz: Float,
    val ppg: Float = 0f,
    val downX: Float = 0f,
    val downY: Float = 0f,
    val downZ: Float = 0f,
) {
    val linearMagnitude: Float get() = sqrt(lx * lx + ly * ly + lz * lz)
    val gyroMagnitude: Float get() = sqrt(gx * gx + gy * gy + gz * gz)
}

/**
 * 동작 구간 자르기 기준값.
 *
 * 단위: 자이로 rad/s, 가속도 m/s², 시간 ms.
 * 실제 워치로 데이터를 모은 뒤 조정한다.
 */
data class SegmenterConfig(
    /** 중력 추정 저역통과 필터의 시간 상수. 길수록 중력이 천천히 따라온다. */
    val gravityTauMs: Float = 300f,
    /** 심박 광센서 기준선(평소 값) 저역통과 필터의 시간 상수. 맥박·천천히 바뀌는 값은 기준선이 따라간다. */
    val ppgTauMs: Float = 1000f,
    /**
     * 심박 광센서(PPG)로도 동작 시작·끝을 잡는다 (손가락만 까딱해도 힘줄이 혈관을 눌러 값이 크게 바뀐다).
     * PPG의 **높이가 아니라 [ppgDeltaMs] 사이 바뀐 양**을 본다. 손을 들거나 손목 각도가 바뀌면 혈류 때문에 PPG 수준이
     * 달라진 채로 머무는데, 높이로 보면 동작이 영영 안 끝난 것으로 보여 모든 동작이 "너무 길다"로 버려졌다(실제로 생긴 문제).
     * 가만히 있을 때의 바뀐 양(맥박)을 [ppgNoiseTauMs]로 평균 내고, 그 [ppgStartFactor]배와 [startPpg] 중 큰 값을 넘으면 시작.
     * 맥박 크기는 사람·차는 세기마다 달라서 고정값만 쓰지 않는다. 단위는 삼성 HR Raw 원시 값.
     * 실측: 핀치 변화폭 약 2500, 주먹 쥐기 약 12000 (docs/samsung-gesture-collect.md).
     */
    val startPpg: Float = 1500f,
    /**
     * PPG로 동작 시작·끝을 잡을지. 실제 워치에서 켜 보니 맥박·혈류 변화 때문에 동작이 끝나지 않아
     * 모든 동작이 "2초 넘게 움직임"으로 버려졌다(2026-12-01). 기준을 데이터로 맞출 때까지 끈다.
     * 꺼도 PPG 변화는 제스처 모양(7번째 채널)에는 들어간다.
     */
    val ppgSegmenting: Boolean = false,
    val ppgStartFactor: Float = 4f,
    /** PPG 바뀐 양이 [quietPpg]와 (맥박 × [ppgQuietFactor]) 중 큰 값보다 작으면 조용하다 */
    val quietPpg: Float = 800f,
    val ppgQuietFactor: Float = 2f,
    val ppgNoiseTauMs: Float = 3000f,
    val ppgDeltaMs: Long = 200,
    /** PPG가 들어오기 시작하고 이 시간 동안은 맥박 크기를 재기만 하고 PPG로 시작을 잡지 않는다 */
    val ppgWarmupMs: Long = 2000,
    /** 이 값을 넘으면 동작이 시작된 것으로 본다. */
    val startGyro: Float = 1.5f,
    val startLinear: Float = 3.0f,
    /**
     * 자이로가 [quietGyro]보다 작고, 가속도 크기가 중력(9.81)과 [quietLinear] 이내로 가까운 상태가
     * [quietHoldMs] 동안 이어지면 동작이 끝난 것으로 본다.
     * 가속도 "크기"만 보기 때문에 손목이 어느 방향으로 기울어진 채 멈춰도 판단할 수 있다.
     */
    val quietGyro: Float = 0.6f,
    val quietLinear: Float = 1.2f,
    val quietHoldMs: Long = 200,
    /** 너무 짧은 움직임(떨림)과 너무 긴 움직임(걷기, 계속 흔들기)은 제스처로 보지 않는다. */
    val minDurationMs: Long = 150,
    val maxDurationMs: Long = 2000,
    /** 동작이 끝난 뒤 이 시간 동안은 새 동작을 받지 않는다. 팔이 제자리로 돌아오는 반동을 무시한다. */
    val cooldownMs: Long = 500,
    /** 시작 기준을 넘기 직전 프레임도 구간에 넣는다. 동작의 첫 움직임을 놓치지 않기 위해서다. */
    val preRollMs: Long = 100,
)

/**
 * 동작 자르기 기록 요약 (원본 값 없이 최댓값·횟수만).
 * @property ppgStart PPG로 동작 시작을 잡는 기준 (맥박에 따라 바뀐다). 0이면 PPG를 아직 못 씀
 */
data class SegmentStats(
    val maxGyro: Float = 0f,
    val maxLinear: Float = 0f,
    val maxPpgChange: Float = 0f,
    val ppgStart: Float = 0f,
    val tooLong: Int = 0,
    val tooShort: Int = 0,
)

/**
 * 연속된 센서 값에서 "제스처 하나에 해당하는 구간"을 잘라낸다.
 *
 * 1. 가속도에서 중력을 뺀다. 중력은 저역통과 필터로 추정한다.
 *    동작이 진행되는 동안에는 중력 추정을 멈춘다. 빠른 움직임이 중력으로 섞여 들어가지 않게 하기 위해서다.
 * 2. 움직임(또는 심박 광센서 변화)이 시작 기준을 넘으면 구간을 열고, 조용한 상태가 이어지면 구간을 닫는다.
 *    "조용함"은 손목 방향과 상관없는 값(자이로 크기, 가속도 크기 ≈ 중력)으로 판단한다.
 *    고정해 둔 중력으로 판단하면 동작 후 손목이 조금만 기울어도 영원히 "움직이는 중"이 되기 때문이다.
 * 3. 구간이 끝나면 중력 추정값을 지금 방향으로 바로 맞춘다.
 * 4. 길이가 적당한 구간만 돌려준다.
 */
class MotionSegmenter(val config: SegmenterConfig = SegmenterConfig()) {

    private enum class State { IDLE, ACTIVE, ABORTED }

    // ── 상태 ──

    private var state = State.IDLE
    private var gravity: FloatArray? = null
    private var ppgBase: Float? = null
    /** 가만히 있을 때 PPG 변화의 평균 크기 (맥박) */
    private var ppgNoise = 0f

    /** 가만히 있을 때 [SegmenterConfig.ppgDeltaMs] 사이 PPG가 바뀌는 평균 크기(맥박, 원시 값). 아직 모르면 0 */
    val ppgPulse: Float get() = ppgNoise
    private var ppgSinceMs: Long? = null
    /** 최근 [SegmenterConfig.ppgDeltaMs] 동안의 PPG 원시 값 (시각, 값) */
    private val ppgRecent = ArrayDeque<Pair<Long, Float>>()

    /** 마지막 [reset] 뒤 기록 요약. 동작이 안 잡혔을 때 왜 그런지 보여주려고 쓴다 (원본 값은 남기지 않는다) */
    var stats = SegmentStats()
        private set
    private var lastTimestampMs: Long? = null
    private var prevT: Long? = null
    private val preRoll = ArrayDeque<MotionFrame>()
    private val active = ArrayList<MotionFrame>()
    private var activeStartMs = 0L
    private var lastLoudMs = 0L
    private var cooldownUntilMs = Long.MIN_VALUE

    // ── 공개 API ──

    /**
     * 센서 값 하나를 넣는다.
     * @return 구간이 막 끝났으면 그 구간의 프레임들, 아니면 null
     */
    fun onSample(sample: SensorSample): List<MotionFrame>? {
        val frame = toFrame(sample)
        val t = frame.timestampMs
        val ppgAbs = ppgChange(t, sample.ppg)
        if (sample.ppg.isNaN()) ppgSinceMs = null else if (ppgSinceMs == null) ppgSinceMs = t
        val ppgReady = config.ppgSegmenting && ppgSinceMs?.let { t - it >= config.ppgWarmupMs } == true
        val ppgStart = maxOf(config.startPpg, config.ppgStartFactor * ppgNoise)
        val ppgLoud = ppgReady && ppgAbs > ppgStart
        val ppgQuiet = !ppgReady || ppgAbs < maxOf(config.quietPpg, config.ppgQuietFactor * ppgNoise)

        val loud = frame.gyroMagnitude > config.startGyro || frame.linearMagnitude > config.startLinear || ppgLoud
        val accelMagnitude = sqrt(sample.ax * sample.ax + sample.ay * sample.ay + sample.az * sample.az)
        val quiet = frame.gyroMagnitude < config.quietGyro &&
            abs(accelMagnitude - GRAVITY) < config.quietLinear && ppgQuiet

        // 가만히 있을 때만 맥박 흔들림 크기를 잰다 (동작 중 값이 섞이면 기준이 올라가 버린다)
        if (state == State.IDLE && !loud && !sample.ppg.isNaN()) {
            val a = config.ppgNoiseTauMs / (config.ppgNoiseTauMs + (t - (prevT ?: t)).coerceAtLeast(0L))
            ppgNoise = a * ppgNoise + (1 - a) * ppgAbs
        }
        prevT = t
        // 요약이 바뀔 때만 새로 만든다 (#259). 전에는 50Hz 샘플마다 copy로 새 객체를 만들었다 (값은 같다)
        val gyroMag = frame.gyroMagnitude
        val linearMag = frame.linearMagnitude
        if (gyroMag > stats.maxGyro || linearMag > stats.maxLinear ||
            (ppgReady && (ppgAbs > stats.maxPpgChange || ppgStart != stats.ppgStart))
        ) {
            stats = stats.copy(
                maxGyro = maxOf(stats.maxGyro, gyroMag),
                maxLinear = maxOf(stats.maxLinear, linearMag),
                maxPpgChange = if (ppgReady) maxOf(stats.maxPpgChange, ppgAbs) else stats.maxPpgChange,
                ppgStart = if (ppgReady) ppgStart else stats.ppgStart,
            )
        }

        when (state) {
            State.IDLE -> {
                if (loud && t >= cooldownUntilMs) {
                    state = State.ACTIVE
                    active.clear()
                    active.addAll(preRoll)
                    active.add(frame)
                    activeStartMs = t
                    lastLoudMs = t
                    preRoll.clear()
                } else {
                    pushPreRoll(frame)
                }
            }

            State.ACTIVE -> {
                active.add(frame)
                if (!quiet) lastLoudMs = t
                if (t - activeStartMs > config.maxDurationMs) {
                    // 너무 오래 움직이면 제스처가 아니다. 조용해질 때까지 기다렸다가 버린다.
                    state = State.ABORTED
                    active.clear()
                    stats = stats.copy(tooLong = stats.tooLong + 1)
                } else if (t - lastLoudMs >= config.quietHoldMs) {
                    snapGravityTo(sample)
                    return finishSegment(t)
                }
            }

            State.ABORTED -> {
                if (!quiet) lastLoudMs = t
                if (t - lastLoudMs >= config.quietHoldMs) {
                    snapGravityTo(sample)
                    state = State.IDLE
                    cooldownUntilMs = t + config.cooldownMs
                }
            }
        }
        return null
    }

    fun reset() {
        state = State.IDLE
        gravity = null
        ppgBase = null
        ppgNoise = 0f
        ppgSinceMs = null
        ppgRecent.clear()
        stats = SegmentStats()
        prevT = null
        lastTimestampMs = null
        preRoll.clear()
        active.clear()
        cooldownUntilMs = Long.MIN_VALUE
    }

    /** 기록 요약만 새로 센다 (warmup 뒤 녹화 부분만 보려고) */
    fun resetStats(keepPpgStart: Float = 0f) {
        stats = SegmentStats(ppgStart = keepPpgStart)
    }

    // ── 내부 계산 ──

    private fun finishSegment(now: Long): List<MotionFrame>? {
        state = State.IDLE
        cooldownUntilMs = now + config.cooldownMs
        // 끝에 붙은 조용한 프레임은 빼고, 마지막으로 움직인 프레임까지만 남긴다.
        val segment = active.filter { it.timestampMs <= lastLoudMs }
        active.clear()
        val duration = lastLoudMs - activeStartMs
        if (duration < config.minDurationMs) stats = stats.copy(tooShort = stats.tooShort + 1)
        return if (duration in config.minDurationMs..config.maxDurationMs) segment else null
    }

    /** PPG가 [SegmenterConfig.ppgDeltaMs] 사이 얼마나 바뀌었는지. 값이 없으면 0 */
    private fun ppgChange(t: Long, ppg: Float): Float {
        if (ppg.isNaN()) {
            ppgRecent.clear()
            return 0f
        }
        ppgRecent.addLast(t to ppg)
        while (ppgRecent.size > 1 && t - ppgRecent.first().first > config.ppgDeltaMs) ppgRecent.removeFirst()
        return ppgRecent.maxOf { abs(ppg - it.second) }
    }

    private fun pushPreRoll(frame: MotionFrame) {
        preRoll.addLast(frame)
        while (preRoll.isNotEmpty() && frame.timestampMs - preRoll.first().timestampMs > config.preRollMs) {
            preRoll.removeFirst()
        }
    }

    /** 멈춘 순간의 가속도를 그대로 중력으로 삼는다. 동작 뒤 손목 방향이 바뀌었어도 바로 따라간다. */
    private fun snapGravityTo(s: SensorSample) {
        gravity = floatArrayOf(s.ax, s.ay, s.az)
        if (!s.ppg.isNaN()) ppgBase = s.ppg // 워치가 손목에서 조금 밀려 PPG 수준이 바뀌었어도 바로 따라간다
    }

    private fun toFrame(s: SensorSample): MotionFrame {
        val g = gravity ?: floatArrayOf(s.ax, s.ay, s.az).also { gravity = it }
        val dt = (s.timestampMs - (lastTimestampMs ?: s.timestampMs)).coerceAtLeast(0L).toFloat()
        lastTimestampMs = s.timestampMs
        // 동작 중(ACTIVE)에만 중력을 고정한다. 버린 동작을 기다리는 동안(ABORTED)에는 계속 따라간다.
        if (state != State.ACTIVE) {
            val alpha = config.gravityTauMs / (config.gravityTauMs + dt)
            g[0] = alpha * g[0] + (1 - alpha) * s.ax
            g[1] = alpha * g[1] + (1 - alpha) * s.ay
            g[2] = alpha * g[2] + (1 - alpha) * s.az
        }
        // 심박 광센서도 중력처럼: 동작 중에는 기준선을 멈춰서, 동작 때문에 바뀐 만큼만 남긴다
        val ppg = if (s.ppg.isNaN()) {
            0f
        } else {
            val base = ppgBase ?: s.ppg
            ppgBase = if (state != State.ACTIVE) {
                val a = config.ppgTauMs / (config.ppgTauMs + dt)
                a * base + (1 - a) * s.ppg
            } else {
                base
            }
            s.ppg - base
        }
        return MotionFrame(s.timestampMs, s.ax - g[0], s.ay - g[1], s.az - g[2], s.gx, s.gy, s.gz, ppg, g[0], g[1], g[2])
    }

    companion object {
        const val GRAVITY = SensorSample.GRAVITY
    }
}
