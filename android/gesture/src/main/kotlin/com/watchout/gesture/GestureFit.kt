// 내 제스처의 시작 자세·길이 확인 (#291). DTW 모양 비교(DtwMatcher) 앞에서 "이 제스처일 리 없는" 동작을 거른다.
// MotionMeta(동작 하나의 시작 자세·길이), GestureFit(맞는지 보기). 기준값은 CLAUDE.md "제스처 데이터"와 같아야 한다.
package com.watchout.gesture

import kotlin.math.acos
import kotlin.math.max
import kotlin.math.roundToLong
import kotlin.math.sqrt

/**
 * 동작 하나의 시작 자세와 길이 (#291).
 *
 * DTW 모양은 중력을 뺀 가속도·회전만 보고 40칸으로 늘이거나 줄여 비교해서, 손목이 어디를 보고 시작했는지와
 * 얼마나 오래 걸렸는지는 모른다. 그래서 팔을 들고 하는 손짓과 책상 위에서 손목만 돌리는 동작이 같아 보였다.
 *
 * @property downX 시작할 때 중력 방향(단위 벡터, 착용 손 보정 뒤 워치 축)
 * @property durationMs 동작 구간 길이 (첫 프레임 ~ 마지막 프레임)
 */
data class MotionMeta(val downX: Float, val downY: Float, val downZ: Float, val durationMs: Long) {
    companion object {
        /** 중력을 이보다 작게 추정했으면(모름) 자세 없이 길이만 쓸 수 없으니 null */
        private const val MIN_GRAVITY = 3f

        /** 동작 구간에서 시작 자세·길이를 꺼낸다. 중력을 모르는 프레임이면 null */
        fun of(frames: List<MotionFrame>): MotionMeta? {
            if (frames.size < 2) return null
            val f = frames.first()
            val n = sqrt(f.downX * f.downX + f.downY * f.downY + f.downZ * f.downZ)
            if (n < MIN_GRAVITY) return null
            return MotionMeta(f.downX / n, f.downY / n, f.downZ / n, frames.last().timestampMs - f.timestampMs)
        }
    }
}

/**
 * 새 동작이 등록한 제스처와 시작 자세·길이가 맞는지 본다 (#291).
 * 제스처에 시연마다 자세·길이가 없으면(이 기능 전에 등록) 보지 않는다.
 */
object GestureFit {
    /**
     * 시작 자세 허용 각도 = 시연끼리 서로 가장 가까운 각도 중 가장 먼 값 × [POSTURE_FACTOR], [POSTURE_MIN_DEG]~[POSTURE_MAX_DEG].
     * 사람이 같은 동작을 해도 손목 각도는 20° 안팎 흔들린다. 손목 방향이 25° 넘게 바뀌면 다른 자세로 보는 보러 오기(#141)와 비슷한 크기.
     * 실물로 맞출 값이다(개발자 모드 로그 "자세 52°/35°")
     */
    const val POSTURE_MIN_DEG = 35f
    const val POSTURE_FACTOR = 1.5f
    const val POSTURE_MAX_DEG = 70f

    /**
     * 길이 허용 범위 = 시연 중 가장 짧은 것 × [DURATION_LOW] − [DURATION_PAD_MS] ~ 가장 긴 것 × [DURATION_HIGH] + [DURATION_PAD_MS].
     * 빨리 하거나 천천히 해도 알아듣게 넉넉히 두되, 0.3초 휙 돌리기와 1초 넘는 손짓은 가른다. 실물로 맞출 값이다
     */
    const val DURATION_LOW = 0.6f
    const val DURATION_HIGH = 1.7f
    const val DURATION_PAD_MS = 100L

    /** 두 자세 사이 각도 (도) */
    fun angleDeg(a: MotionMeta, b: MotionMeta): Float {
        val dot = (a.downX * b.downX + a.downY * b.downY + a.downZ * b.downZ).coerceIn(-1f, 1f)
        return Math.toDegrees(acos(dot).toDouble()).toFloat()
    }

    /** 제스처의 시작 자세 허용 각도. 시연이 하나면 가장 넓게 */
    fun postureLimitDeg(metas: List<MotionMeta>): Float {
        if (metas.size < 2) return POSTURE_MAX_DEG
        val spread = metas.indices.maxOf { i -> metas.indices.filter { it != i }.minOf { angleDeg(metas[i], metas[it]) } }
        return (spread * POSTURE_FACTOR).coerceIn(POSTURE_MIN_DEG, POSTURE_MAX_DEG)
    }

    /** 제스처의 길이 허용 범위 (ms) */
    fun durationRange(metas: List<MotionMeta>): LongRange {
        val lo = max(0L, (metas.minOf { it.durationMs } * DURATION_LOW).roundToLong() - DURATION_PAD_MS)
        val hi = (metas.maxOf { it.durationMs } * DURATION_HIGH).roundToLong() + DURATION_PAD_MS
        return lo..hi
    }

    /**
     * 새 동작([meta])이 제스처 [g]와 안 맞는 까닭. 맞거나 볼 수 없으면(자세·길이 모름) null.
     * 예) "자세 52°/35°", "길이 0.3초/0.5~1.4초"
     */
    fun misfit(meta: MotionMeta?, g: CustomGesture): String? {
        if (meta == null || !g.hasMeta) return null
        val metas = g.metas
        val deg = metas.minOf { angleDeg(meta, it) }
        val limit = postureLimitDeg(metas)
        if (deg > limit) return "자세 %.0f°/%.0f°".format(deg, limit)
        val range = durationRange(metas)
        if (meta.durationMs !in range) {
            return "길이 %.1f초/%.1f~%.1f초".format(meta.durationMs / 1000f, range.first / 1000f, range.last / 1000f)
        }
        return null
    }

    /** 한 줄 요약 (로그용): 허용 자세 각도와 길이 범위 */
    fun describe(g: CustomGesture): String {
        if (!g.hasMeta) return "자세·길이 없음(다시 등록하면 확인)"
        val r = durationRange(g.metas)
        return "자세 %.0f° 안 · 길이 %.1f~%.1f초".format(postureLimitDeg(g.metas), r.first / 1000f, r.last / 1000f)
    }
}
