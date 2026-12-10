// 사진 크게 보기의 확대·이동 계산 (#198). 화면 코드와 떼어 테스트한다.
package com.watchout.mobile.ui

/** 사진 확대 상태: 배율과 가운데에서 옮긴 거리(픽셀) */
data class Zoom(val scale: Float = 1f, val offsetX: Float = 0f, val offsetY: Float = 0f)

/**
 * 두 손가락 확대·끌기, 두 번 누르기를 계산한다 (#198).
 * 배율은 1~[MAX]배. 확대한 만큼만 옮길 수 있어서 사진 가장자리 밖(빈 검은 화면)으로 밀려나지 않는다.
 */
object PhotoZoom {
    const val MAX = 5f

    /** 두 번 누르면 이 배율로 확대 (확대돼 있으면 원래대로) */
    const val DOUBLE_TAP = 2.5f

    /**
     * @param zoomChange 이번 손가락 움직임의 배율 변화 (1이면 그대로)
     * @param panX·panY 이번에 끈 거리(픽셀)
     * @param width·height 사진이 그려지는 칸의 크기(픽셀)
     */
    fun transform(z: Zoom, zoomChange: Float, panX: Float, panY: Float, width: Float, height: Float): Zoom {
        val scale = (z.scale * zoomChange).coerceIn(1f, MAX)
        if (scale <= 1f) return Zoom()
        return Zoom(scale, clamp(z.offsetX + panX, width, scale), clamp(z.offsetY + panY, height, scale))
    }

    fun toggle(z: Zoom): Zoom = if (z.scale > 1f) Zoom() else Zoom(DOUBLE_TAP)

    /** 가운데 기준으로 확대하면 한쪽으로 (크기 × (배율 - 1) / 2)까지 옮길 수 있다 */
    private fun clamp(offset: Float, size: Float, scale: Float): Float {
        val max = size * (scale - 1f) / 2f
        return offset.coerceIn(-max, max)
    }
}
