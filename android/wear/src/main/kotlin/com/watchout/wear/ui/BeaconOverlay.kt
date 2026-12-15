// 빛 신호 화면 (#102): 화면 전체를 흰/검으로 깜빡여 로봇카 팔 카메라가 사용자를 찾게 한다.
// 깜빡이는 동안 화면 켜짐 유지·최대 밝기, 누르면 끄기. 깜빡임 시각은 demo/Beacon이 정한다.
package com.watchout.wear.ui

import android.view.WindowManager
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import com.watchout.gesture.FallCoordinator
import com.watchout.wear.core.BeaconUi
import com.watchout.wear.core.WatchState

/**
 * 빛 신호 화면 (#102). 화면 전체를 흰색 ↔ 검은색으로 깜빡여서 로봇카 팔 카메라가 찾게 한다.
 *
 * - 흰 화면일 때는 글자를 넣지 않는다. 빛이 고르게 넓을수록 카메라가 잘 찾는다.
 * - 검은 화면일 때만 작은 회색 안내 글자를 보여준다 (카메라에는 거의 안 보일 만큼 어둡게).
 * - 깜빡이는 동안 화면이 꺼지지 않게 하고, 밝기를 최대로 올린다. 끝나면 원래대로 돌려놓는다.
 * - 아무 데나 누르면 [onTap] (끄기).
 */
@Composable
fun BeaconOverlay(beacon: BeaconUi, onTap: () -> Unit) {
    KeepScreenBright()
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(if (beacon.bright) Color.White else Color.Black)
            .clickable(onClick = onTap)
            .padding(28.dp),
        contentAlignment = Alignment.Center,
    ) {
        if (!beacon.bright) {
            Text(
                if (beacon.test) {
                    // 시간으로 꺼지지 않아서(#172) 남은 초 대신 끄는 방법을 보여 준다
                    "💡 빛 신호 테스트\n눌러서 끄기"
                } else {
                    "💡 화면을 로봇카 쪽으로\n눌러서 그만 · 오면 꺼져요"
                },
                style = MaterialTheme.typography.caption2,
                color = Color(0xFF555555),
                textAlign = TextAlign.Center,
            )
        }
    }
}

/**
 * 이 화면이 떠 있는 동안: 화면 켜짐 유지 + 최대 밝기 + (꺼져 있던) 화면 켜기.
 * 사라지면 원래 밝기·설정으로 되돌린다.
 */
@Composable
private fun KeepScreenBright() {
    val activity = LocalActivity.current ?: return
    DisposableEffect(activity) {
        val window = activity.window
        val oldBrightness = window.attributes.screenBrightness
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.attributes = window.attributes.apply { screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_FULL }
        activity.setTurnScreenOn(true)
        activity.setShowWhenLocked(true)
        onDispose {
            window.attributes = window.attributes.apply { screenBrightness = oldBrightness }
            // 낙상 "괜찮으세요?"를 묻는 중이면 그 화면이 켠 잠금 화면 위 표시·화면 켜기·켜짐 유지를 지우지 않는다 (#259).
            // 지우면 묻는 화면이 잠금 화면 뒤로 숨거나 꺼질 수 있다. 묻기가 끝나면 MainActivity가 정리한다
            if (WatchState.fall?.phase == FallCoordinator.Phase.ASKING) return@onDispose
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            activity.setTurnScreenOn(false)
            activity.setShowWhenLocked(false)
        }
    }
}
