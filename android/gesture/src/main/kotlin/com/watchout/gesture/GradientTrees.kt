// PC(sklearn HistGradientBoosting)에서 학습한 "결정 트리 더하기" 모델 하나를 워치에서 계산한다.
// 낙상 모델(FallModel, #163)과 제스처 문지기(GestureGate, #44)가 같이 쓴다. 글자 형식은 tools/tree_export.py가 쓴다.
package com.watchout.gesture

import kotlin.math.exp

/**
 * 결정 트리를 더하는 모델 하나 + 순위표 (#163, #44).
 *
 * 확률 = sigmoid(baseline + 트리마다 잎 값의 합). 트리 마디는 `x[feature] <= threshold`면 왼쪽(값이 없으면 missingLeft 쪽).
 * [ref]는 학습 때 떼어 둔 음성 예시(일상 동작)의 확률 분위표다. [rank]는 p가 그중 몇 %보다 큰지(0~1)를 준다.
 *
 * 글자 형식 (`#` 줄은 무시):
 * ```
 * model <이름> <특징 수> <baseline> <트리 수>
 * tree <마디 수>
 * <잎 0/1> <특징> <기준값> <빈값 왼쪽 0/1> <왼쪽> <오른쪽> <값>   ← 마디 수만큼
 * ref <이름> <개수> <값들...>
 * ```
 */
class GradientTrees private constructor(
    val name: String,
    val nFeatures: Int,
    private val baseline: Double,
    private val trees: List<Tree>,
    private val ref: DoubleArray,
) {
    /** 낙상·제스처일 확률 (0~1) */
    fun proba(x: DoubleArray): Double {
        require(x.size == nFeatures) { "특징 ${x.size}개, 모델은 ${nFeatures}개" }
        var raw = baseline
        for (t in trees) raw += t.value(x)
        return 1.0 / (1.0 + exp(-raw))
    }

    /** 음성 예시 확률 분위표에서 p의 자리(0~1). numpy.interp(p, ref, 0..1)와 같다 */
    fun rank(p: Double): Double {
        val n = ref.size
        if (p < ref[0]) return 0.0
        if (p >= ref[n - 1]) return 1.0
        // ref[j] <= p < ref[j+1]인 가장 큰 j (같은 값이 여럿이면 마지막 것)
        var lo = 0
        var hi = n - 1
        while (hi - lo > 1) {
            val mid = (lo + hi) ushr 1
            if (ref[mid] <= p) lo = mid else hi = mid
        }
        val q0 = lo.toDouble() / (n - 1)
        val q1 = hi.toDouble() / (n - 1)
        return q0 + (q1 - q0) * (p - ref[lo]) / (ref[hi] - ref[lo])
    }

    /** 트리 하나 */
    private class Tree(
        val leaf: BooleanArray,
        val feature: IntArray,
        val threshold: DoubleArray,
        val missingLeft: BooleanArray,
        val left: IntArray,
        val right: IntArray,
        val value: DoubleArray,
    ) {
        fun value(x: DoubleArray): Double {
            var i = 0
            while (!leaf[i]) {
                val v = x[feature[i]]
                val goLeft = if (v.isNaN()) missingLeft[i] else v <= threshold[i]
                i = if (goLeft) left[i] else right[i]
            }
            return value[i]
        }
    }

    companion object {
        /** `model` 줄부터 `ref` 줄까지 하나를 읽는다. [lines]는 빈 줄·`#` 줄을 뺀 것 */
        fun read(lines: Iterator<String>): GradientTrees {
            val m = lines.next().split(" ")
            require(m[0] == "model") { "model 줄이 아니다: ${m[0]}" }
            val trees = List(m[4].toInt()) {
                val nNodes = lines.next().split(" ")[1].toInt()
                val leaf = BooleanArray(nNodes)
                val feature = IntArray(nNodes)
                val threshold = DoubleArray(nNodes)
                val missingLeft = BooleanArray(nNodes)
                val left = IntArray(nNodes)
                val right = IntArray(nNodes)
                val value = DoubleArray(nNodes)
                for (k in 0 until nNodes) {
                    val p = lines.next().split(" ")
                    leaf[k] = p[0] == "1"
                    feature[k] = p[1].toInt()
                    threshold[k] = p[2].toDouble()
                    missingLeft[k] = p[3] == "1"
                    left[k] = p[4].toInt()
                    right[k] = p[5].toInt()
                    value[k] = p[6].toDouble()
                }
                Tree(leaf, feature, threshold, missingLeft, left, right, value)
            }
            val r = lines.next().split(" ")
            require(r[0] == "ref" && r[1] == m[1]) { "ref 줄이 맞지 않다" }
            val ref = DoubleArray(r[2].toInt()) { r[3 + it].toDouble() }
            return GradientTrees(m[1], m[2].toInt(), m[3].toDouble(), trees, ref)
        }

        /** 머리 줄 `<종류> <판> k v k v ...` → 종류를 확인하고 k → v */
        fun header(line: String, kind: String): Map<String, String> {
            val head = line.split(" ")
            require(head[0] == kind && head[1] == "1") { "모르는 모델 형식: ${head.take(2)}" }
            return head.drop(2).chunked(2).associate { it[0] to it[1] }
        }

        /** 빈 줄과 `#` 줄을 뺀 줄들 */
        fun contentLines(text: String): Iterator<String> =
            text.lineSequence().map { it.trimEnd() }.filter { it.isNotBlank() && !it.startsWith("#") }.iterator()
    }
}
