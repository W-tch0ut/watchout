// 내 제스처 등록 품질 알려 주기 (#291): 시연을 하나씩 빼고 맞히기(예상 인식), 다른 제스처와 겹침, 광센서 흔들림.
// 등록 화면(워치 혼자·폰에서 시작)이 시연을 더할 때마다·저장할 때 부른다. 계산은 DtwMatcher·GestureFit을 그대로 쓴다.
package com.watchout.gesture

/**
 * 등록 중인 제스처의 품질.
 *
 * @property hits 시연을 하나씩 빼고 나머지로 만든 제스처가 뺀 시연을 알아들은 수 (예상 인식)
 * @property total 그렇게 본 시연 수. 시연이 [GestureQuality.MIN_DEMOS_FOR_ESTIMATE]개보다 적으면 0(아직 모름)
 * @property similar 서로 알아들을 만큼 비슷한 다른 제스처 이름들
 * @property ppgNoisy 시연에 광센서 값이 있는데 흔들려서 움직임만 보게 됐나 ([DtwMatcher.ppgHelps])
 */
data class RegQuality(val hits: Int, val total: Int, val similar: List<String>, val ppgNoisy: Boolean) {
    /** 예상 인식이 이 비율보다 낮으면 "더 해 주세요" */
    val low: Boolean get() = total > 0 && hits < total * GestureQuality.GOOD_RATIO

    /** 화면에 보일 몇 줄. 예) "예상 인식 4/5\n⚠ 비슷한 제스처: 부르기" (알릴 것이 없으면 빈 글) */
    val summary: String
        get() = buildList {
            if (total > 0) add("예상 인식 $hits/$total" + if (low) " · 같은 동작으로 더 해 주세요" else "")
            if (similar.isNotEmpty()) add("⚠ 비슷한 제스처: ${similar.joinToString(", ")}")
            if (ppgNoisy) add("광센서가 흔들려요. 워치를 조여 주세요")
        }.joinToString("\n")
}

object GestureQuality {
    /** 시연을 하나씩 빼 보려면 적어도 이만큼 있어야 한다 (빼고 남은 둘로 만들 수 있게) */
    const val MIN_DEMOS_FOR_ESTIMATE = 3

    /** 예상 인식이 이 비율 아래면 낮다고 알린다 */
    const val GOOD_RATIO = 0.8f

    /**
     * 시연들([demos], [metas])로 만들 제스처의 품질.
     *
     * - 예상 인식: 시연 i를 빼고 나머지로 [DtwMatcher.register]한 제스처가 시연 i를 [DtwMatcher.match]로 알아듣나.
     *   실제로 쓸 때 새 손짓이 시연들 사이에 얼마나 잘 들어오는지 어림한다. 약한 시연은 등록과 같이 빼고 본다.
     * - 비슷한 제스처: 새 제스처의 시연을 다른 제스처가 알아듣거나, 다른 제스처의 시연을 새 제스처가 알아들으면 비슷하다.
     *   그대로 쓰면 둘 중 엉뚱한 쪽으로 잡힐 수 있다.
     *
     * @param others 이미 등록한 제스처들 (같은 이름이면 빼고 넘긴다)
     * @param slack 실제 비교와 같은 넓히기 ("화면 볼 때만"이면 [DtwMatcher.SCREEN_ON_SLACK])
     */
    fun check(
        demos: List<FloatArray>,
        metas: List<MotionMeta?>,
        others: List<CustomGesture>,
        slack: Float = 1f,
    ): RegQuality {
        if (demos.size < 2) return RegQuality(0, 0, emptyList(), false)
        val g = DtwMatcher.register(ID, "", CarCommand.STOP, demos, metas)
        val metaOf = { gesture: CustomGesture, i: Int -> if (gesture.hasMeta) gesture.metas[i] else null }

        var hits = 0
        var total = 0
        if (g.templates.size >= MIN_DEMOS_FOR_ESTIMATE) {
            for (i in g.templates.indices) {
                val rest = g.templates.indices.filter { it != i }
                val sub = DtwMatcher.register(
                    ID, "", CarCommand.STOP,
                    rest.map { g.templates[it] },
                    if (g.hasMeta) rest.map { g.metas[it] } else emptyList(),
                )
                total++
                if (DtwMatcher.match(g.templates[i], listOf(sub), slack, metaOf(g, i)) != null) hits++
            }
        }

        val similar = others.filter { o ->
            g.templates.indices.any { DtwMatcher.match(g.templates[it], listOf(o), slack, metaOf(g, it)) != null } ||
                o.templates.indices.any { DtwMatcher.match(o.templates[it], listOf(g), slack, metaOf(o, it)) != null }
        }.map { it.name }

        val ppgNoisy = g.templates.any { DtwMatcher.hasPpg(it) } && !g.usePpg
        return RegQuality(hits, total, similar, ppgNoisy)
    }

    private const val ID = "quality-check"
}
