// 제스처 문지기(#44): MotionSegmenter가 자른 동작 하나가 "일부러 한 제스처"인지 "평소 움직임"인지 점수를 낸다.
// 내 제스처 비교(DtwMatcher) 앞에 두어 평소 손짓으로 로봇카가 잘못 불리는 것을 줄인다. 어떤 제스처인지는 따지지 않는다.
// 특징 계산은 여기 한 곳에만 있다. PC 학습도 이 코드로 특징을 뽑는다(GateDataDump → tools/gesture_gate/train_gate.py).
package com.watchout.gesture

import java.io.InputStream
import kotlin.math.abs
import kotlin.math.sqrt

/**
 * 제스처 문지기 (#44). 학습한 [GradientTrees] 하나로 동작 구간이 제스처일 확률을 낸다.
 *
 * 사용자가 직접 등록하는 "내 제스처"를 그대로 두려고, 문지기는 **제스처냐 아니냐만** 본다 (2026-12-03 결정).
 * 모델 파일(resources/gesture_gate.txt)이 없으면 [load]가 null을 준다. 아직 우리 워치 녹화가 없어서 지금은 없다.
 *
 * @property cut 이 점수(음성 예시 중 순위, 0~1) 이상이면 제스처로 본다. 학습 때 "제스처를 [keep]만큼 남기는" 값으로 정한다
 */
class GestureGate private constructor(
    private val trees: GradientTrees,
    val cut: Double,
    val keep: Double,
) {
    /** @property proba 제스처일 확률 @property score 평소 움직임 중 순위 (0~1) @property pass [cut] 이상 */
    data class Result(val proba: Double, val score: Double, val pass: Boolean)

    fun check(frames: List<MotionFrame>): Result {
        val p = trees.proba(GestureGateFeatures.of(frames))
        val s = trees.rank(p)
        return Result(p, s, s >= cut)
    }

    companion object {
        /** 이 모듈에 들어 있는 문지기. 아직 학습한 파일이 없으면 null */
        fun load(): GestureGate? =
            GestureGate::class.java.getResourceAsStream("/gesture_gate.txt")?.use { parse(it) }

        /** `gesturegate 1 cut <값> keep <값>` 머리 줄 + 모델 하나 */
        fun parse(input: InputStream): GestureGate {
            val lines = GradientTrees.contentLines(input.bufferedReader().readText())
            val kv = GradientTrees.header(lines.next(), "gesturegate")
            val trees = GradientTrees.read(lines)
            require(trees.nFeatures == GestureGateFeatures.COUNT) { "특징 수가 다르다: ${trees.nFeatures}" }
            return GestureGate(trees, kv.getValue("cut").toDouble(), kv["keep"]?.toDouble() ?: Double.NaN)
        }
    }
}

/**
 * 문지기 특징 [COUNT]개. 순서를 바꾸면 모델을 다시 학습해야 한다.
 *
 * 8가지 값(중력 뺀 가속도 x·y·z, 자이로 x·y·z, 가속도 크기, 자이로 크기)마다
 * 평균·표준편차·최소·최대·이웃 차이 평균·이웃 차이 최대·최대가 나온 자리(0~1) 7개 = 56개,
 * 길이(초) 1개, 가속도 크기·자이로 크기의 앞·가운데·뒤 3등분 평균 6개.
 */
object GestureGateFeatures {
    const val COUNT = 8 * 7 + 1 + 6

    /** 특징 이름 (학습 표의 열 이름) */
    val names: List<String> = buildList {
        for (c in listOf("lx", "ly", "lz", "gx", "gy", "gz", "lmag", "gmag")) {
            for (f in listOf("mean", "std", "min", "max", "dmean", "dmax", "argmax")) add("${c}_$f")
        }
        add("dur_s")
        for (c in listOf("lmag", "gmag")) for (p in listOf("t1", "t2", "t3")) add("${c}_$p")
    }

    fun of(frames: List<MotionFrame>): DoubleArray {
        require(frames.size >= 2) { "프레임이 너무 적어요" }
        val n = frames.size
        val series = listOf<(MotionFrame) -> Double>(
            { it.lx.toDouble() }, { it.ly.toDouble() }, { it.lz.toDouble() },
            { it.gx.toDouble() }, { it.gy.toDouble() }, { it.gz.toDouble() },
            { it.linearMagnitude.toDouble() }, { it.gyroMagnitude.toDouble() },
        ).map { f -> DoubleArray(n) { f(frames[it]) } }
        val out = ArrayList<Double>(COUNT)
        for (x in series) {
            val mean = x.average()
            out += mean
            out += sqrt(x.sumOf { (it - mean) * (it - mean) } / n)
            out += x.min()
            out += x.max()
            val d = DoubleArray(n - 1) { abs(x[it + 1] - x[it]) }
            out += d.average()
            out += d.max()
            out += x.indices.maxBy { x[it] }.toDouble() / (n - 1)
        }
        out += (frames.last().timestampMs - frames.first().timestampMs) / 1000.0
        for (x in series.subList(6, 8)) {
            for (k in 0 until 3) {
                val from = k * n / 3
                val to = maxOf(from + 1, (k + 1) * n / 3)
                out += (from until to).sumOf { x[it] } / (to - from)
            }
        }
        check(out.size == COUNT)
        return out.toDoubleArray()
    }
}
