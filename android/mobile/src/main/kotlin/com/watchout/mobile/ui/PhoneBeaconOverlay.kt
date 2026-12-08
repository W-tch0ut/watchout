// 폰 빛 신호 화면 (#148·#153). PhoneBeacon이 켜져 있는 동안 앱 맨 위를 흰/검으로 깜빡이고,
// 누르면 끄고 로봇카에 멈춤을 보낸다(테스트는 끄기만). 떠 있는 동안 화면 켜짐·밝기 최대.
package com.watchout.mobile.ui

import android.view.WindowManager
import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.gesture.CarButtons
import com.watchout.gesture.CarCommand
import com.watchout.gesture.CarProtocol
import com.watchout.mobile.car.PhoneBeacon
import com.watchout.mobile.car.PhoneBeaconFrame
import com.watchout.mobile.car.PhoneCarCommands
import kotlinx.coroutines.delay

/**
 * 폰 빛 신호 화면 (#148). [PhoneBeacon.active]인 동안 앱 맨 위를 덮고 흰/검으로 깜빡인다.
 * 앱의 어느 화면(🚗 로봇카 탭, 💬 채팅 등)에서 불렀든 보이도록 [com.watchout.mobile.MainActivity]가 가장 위에 그린다.
 *
 * - 깜빡이는 빠르기는 직접 정하지 않고 [PhoneBeacon.frame]이 주는 대로 그린다 (1초에 3번 넘지 않게 공용 코드가 막는다)
 * - 떠 있는 동안 화면 켜짐 유지 + 밝기 최대. 사라지면 원래대로
 * - **아무 데나 누르면** 끄고 로봇카에 멈춤을 보낸다 (워치 빛 신호와 같은 규칙, CLAUDE.md "워치 빛 신호")
 * - 빛 신호 테스트(#153)일 때는 누르면 끄기만 한다. 로봇카에 아무것도 보내지 않았으니 멈출 것도 없다
 */
@Composable
fun PhoneBeaconOverlay(beacon: PhoneBeacon = PhoneBeacon.shared) {
    val active by beacon.active.collectAsStateWithLifecycle()
    if (!active) return
    val context = LocalContext.current
    var frame by remember { mutableStateOf(beacon.frame()) }

    // 밝기가 바뀌는 때(250ms)마다 다시 그린다. 꺼지면(누름·로봇카 도착·다른 명령) frame()이 null을 주고 화면이 사라진다
    LaunchedEffect(beacon) {
        while (true) {
            val f = beacon.frame() ?: break
            frame = f
            delay(f.msUntilChange.coerceAtLeast(1))
        }
        frame = null
    }

    KeepScreenBright()
    BeaconFlash(frame) {
        val test = frame?.test == true
        beacon.stop()
        if (test) return@BeaconFlash
        val stop = CarProtocol.command(CarCommand.STOP, CarButtons.SOURCE, gesture = null, ts = System.currentTimeMillis())
        PhoneCarCommands.send(context, stop)
    }
}

/** 화면 한 장: 흰색 또는 검은색. 글자는 검은 동안에만 흐리게 보여서 흰 빛을 가리지 않는다 */
@Composable
private fun BeaconFlash(frame: PhoneBeaconFrame?, onTap: () -> Unit) {
    val bright = frame?.bright ?: false
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(if (bright) Color.White else Color.Black)
            .clickable(onClick = onTap)
            .safeDrawingPadding()
            .padding(32.dp),
        contentAlignment = Alignment.BottomCenter,
    ) {
        if (!bright && frame != null) {
            Text(
                if (frame.test) {
                    "💡 빛 신호 테스트\n로봇카에는 아무것도 보내지 않아요\n\n눌러서 끄기 · 로봇카가 오면 저절로 꺼져요"
                } else {
                    "💡 로봇카가 찾는 중이에요\n화면을 로봇카 쪽으로 보여 주세요\n\n눌러서 멈추기 · 로봇카가 오면 저절로 꺼져요"
                },
                style = MaterialTheme.typography.bodyLarge,
                color = Color(0xFF777777),
                textAlign = TextAlign.Center,
            )
        }
    }
}

/** 이 화면이 떠 있는 동안 화면 켜짐 유지 + 최대 밝기. 사라지면 원래 밝기·설정으로 되돌린다 (워치 BeaconOverlay와 같은 방법) */
@Composable
private fun KeepScreenBright() {
    val activity = LocalActivity.current ?: return
    DisposableEffect(activity) {
        val window = activity.window
        val oldBrightness = window.attributes.screenBrightness
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.attributes = window.attributes.apply { screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_FULL }
        onDispose {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            window.attributes = window.attributes.apply { screenBrightness = oldBrightness }
        }
    }
}
