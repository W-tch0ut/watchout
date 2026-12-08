// 종이비행기(보내기) 아이콘 하나. 채팅 화면의 보내기 버튼이 쓴다.
package com.watchout.mobile.ui

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.dp

/** 종이비행기(보내기) 아이콘. 메시지 앱의 "보내기"와 같은 모양 (Material "Send" 경로) */
val PaperPlane: ImageVector by lazy {
    ImageVector.Builder(name = "PaperPlane", defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
        .addPath(
            pathData = PathParser().parsePathString("M2.01,21L23,12 2.01,3 2,10l15,2 -15,2z").toNodes(),
            fill = SolidColor(Color.White),
        )
        .build()
}
