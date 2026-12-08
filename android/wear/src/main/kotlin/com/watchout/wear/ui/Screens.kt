// 여러 워치 화면이 같이 쓰는 조각: 공용 색, 세로 목록 화면(ListScreen), 화면 켜짐 유지(KeepScreenOn),
// 개발자 모드 제목(DevTitle, 7번 누르기), 심박 센서 권한 이름.
// 화면별 코드는 MenuScreens·DemoScreens·FallScreens·ChatScreens·VoiceScreen에 있다.
// 도구 앱(src/tools, #180)의 ToolsMenuScreen·GestureToolScreens·SamsungCollectScreen도 이 조각을 같이 쓴다.
package com.watchout.wear.ui

import android.Manifest
import android.os.Build
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.ScalingLazyListScope
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.PositionIndicator
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText

// ── 공용 색 ──

/** 강조(파랑): 알아들은 결과, 연결됨, 펫 말풍선 */
internal val Blue = Color(0xFF8AB4F8)

/** 녹화·듣는 중(빨강) */
internal val Red = Color(0xFFFF5252)

/** 주의(주황): 기준을 넘은 움직임, 연결 중, 허용 필요 */
internal val Orange = Color(0xFFFFB74D)

/** 경고 글자(연한 빨강): 센서·음성 인식이 없을 때 */
internal val WarnPink = Color(0xFFFF8A80)

// ── 공용 화면 조각 ──

/** 시계·스크롤 표시가 붙은 세로 목록 화면 */
@Composable
internal fun ListScreen(content: ScalingLazyListScope.() -> Unit) {
    val state = rememberScalingLazyListState()
    Scaffold(
        timeText = { TimeText() },
        positionIndicator = { PositionIndicator(scalingLazyListState = state) },
    ) {
        ScalingLazyColumn(
            modifier = Modifier.fillMaxSize(),
            state = state,
            horizontalAlignment = Alignment.CenterHorizontally,
            content = content,
        )
    }
}

/** 화면이 보이는 동안 화면이 꺼지지 않게 한다. 제스처를 하는 동안 화면이 꺼지면 센서가 멈춘다. */
@Composable
internal fun KeepScreenOn() {
    val view = LocalView.current
    DisposableEffect(view) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }
}

/** 제목. 7번 연달아 누르면 개발자 모드를 켜고 끈다 (안드로이드 '빌드 번호 7번 누르기'와 같은 방식) */
@Composable
internal fun DevTitle(onTitleTap: () -> Unit, small: Boolean = false) {
    Text(
        "WatchOut",
        style = if (small) MaterialTheme.typography.caption1 else MaterialTheme.typography.title3,
        color = if (small) Color.Gray else Color.Unspecified,
        modifier = Modifier.clickable(
            interactionSource = remember { MutableInteractionSource() },
            indication = null,
            onClick = onTitleTap,
        ),
    )
}

// ── 권한 ──

/** 심박 센서 권한. Android 16(API 36)부터 이름이 바뀌었다 (제스처 인식·삼성 제스처 수집에 심박 광센서를 쓴다) */
internal fun heartRatePermission(): String =
    if (Build.VERSION.SDK_INT >= 36) "android.permission.health.READ_HEART_RATE" else Manifest.permission.BODY_SENSORS
