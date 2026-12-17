// 실제 워치 앱(app)의 유일한 화면(액티비티): 화면 이동(navigation)과, 어느 화면에서든 위에 덮는 오버레이를 그린다.
// 오버레이: 빛 신호(#102), 낙상 "괜찮으세요?"·결과(#45, #138), 폰에서 시작한 제스처 등록.
// "괜찮으세요?"를 묻는 동안만 잠금 화면 위에 보이고 화면을 켠다 (#138).
// 폰이 필요 없는 개발 도구는 따로 설치하는 "WatchOut 도구" 앱(src/tools, ToolsActivity)에 있다 (#180).
package com.watchout.wear

import android.Manifest
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.navigation.SwipeDismissableNavHost
import androidx.wear.compose.navigation.composable
import androidx.wear.compose.navigation.rememberSwipeDismissableNavController
import com.watchout.gesture.CarCommand
import com.watchout.gesture.FallCoordinator
import com.watchout.wear.core.Beacon
import com.watchout.wear.core.WatchState
import com.watchout.wear.core.WatchViewModel
import com.watchout.wear.core.PhoneLink
import com.watchout.wear.core.WatchOutService
import com.watchout.wear.ui.BeaconOverlay
import com.watchout.wear.ui.CarScreen
import com.watchout.wear.ui.ChatScreen
import com.watchout.wear.ui.FallOverlay
import com.watchout.wear.ui.FallScreen
import com.watchout.wear.ui.GesturesScreen
import com.watchout.wear.ui.MenuScreen
import com.watchout.wear.ui.NewGestureScreen
import com.watchout.wear.ui.RegisterGestureScreen
import com.watchout.wear.ui.RemoteRegOverlay
import com.watchout.wear.ui.VoiceScreen
import com.watchout.wear.ui.heartRatePermission
import com.watchout.wear.voice.VoiceViewModel

/**
 * 화면 구성. 오른쪽으로 밀면 이전 화면으로 돌아간다.
 *
 * menu ─┬─ car                 로봇카 연결 상태, 최근 기록 (연결은 폰 앱)  (사용자)
 *       ├─ gestures ─ gesture_new ─ gesture_register/{i}   내 제스처 목록 (등록은 폰 앱, 워치 등록은 개발자 모드)
 *       ├─ chat                펫 채팅 (말하기 → 폰 → 서버, #113)      (사용자)
 *       ├─ voice               음성 명령 (삼성 음성 입력 #325, 없으면 누른 채로 말하기 #69) (개발자 모드)
 *       └─ fall                낙상 감지 켜기·테스트                   (개발자 모드)
 *
 * 실시간 인식·데이터 모으기·삼성 제스처 수집·빛 신호 테스트는 따로 설치하는 "WatchOut 도구" 앱(src/tools의 ToolsActivity, #180)에 있다.
 *
 * "이리 와"를 보낸 뒤의 빛 신호([BeaconOverlay], #102), 낙상 의심·결과([FallOverlay])와 폰에서 시작한 제스처 등록([RemoteRegOverlay])은 어느 화면에 있든 위에 덮어서 보여준다.
 */
class MainActivity : ComponentActivity() {

    // ── 액티비티 수명 ──

    // 이미 만들어진 화면을 앞으로 가져올 때(전체 화면 알림·감지 서비스)도 잠금 화면 설정을 다시 맞춘다.
    // Compose의 LaunchedEffect는 화면이 보이기 전에 늦게 돌 수 있어서 여기서 먼저 한다
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        showOverLockScreen(WatchState.fall?.phase == FallCoordinator.Phase.ASKING)
    }

    override fun onStart() {
        super.onStart()
        showOverLockScreen(WatchState.fall?.phase == FallCoordinator.Phase.ASKING)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        // 낙상 알림의 전체 화면 팝업으로 열렸을 때, 첫 화면부터 잠금 화면 위에 보이게 (#138)
        if (WatchState.fall?.phase == FallCoordinator.Phase.ASKING) showOverLockScreen(true)
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                val demo: WatchViewModel = viewModel()
                val sensorsAvailable = remember { SensorStreamer.hasMotionSensors(this@MainActivity) }
                // 화면이 다시 보일 때, 그리고 어디서든 제스처가 바뀌었을 때 목록을 파일에서 다시 읽는다
                LifecycleResumeEffect(WatchState.gesturesVersion) {
                    demo.refreshGestures()
                    onPauseOrDispose { }
                }
                // 화면이 보일 때: 폰이 알려준 로봇카 상태를 읽고, 막혔던 감지 시작을 하고, 제스처 목록을 폰에 올린다
                LifecycleResumeEffect(Unit) {
                    PhoneLink.onAppOpened(this@MainActivity)
                    onPauseOrDispose { }
                }
                // 앱을 열 때 한 번 묻는다 (#325: 전에는 🚗 화면에 들어가야 물어서, 새로 깐 워치는 알림이 꺼진 채
                // 낙상 "괜찮으세요?" 화면이 안 떴다. 2026-12-17 실물)
                // - 알림: 감지 중 알림·낙상 알림 (안드로이드 13+)
                // - 심박: 제스처 인식에 심박 광센서(PPG)를 쓴다. 거절하면 가속도·자이로만으로 인식한다
                val permissions = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { }
                LaunchedEffect(Unit) {
                    val asks = buildList {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) add(Manifest.permission.POST_NOTIFICATIONS)
                        add(heartRatePermission())
                    }
                    permissions.launch(asks.toTypedArray())
                }
                val nav = rememberSwipeDismissableNavController()
                Box {
                    SwipeDismissableNavHost(navController = nav, startDestination = "menu") {
                        composable("menu") {
                            MenuScreen(
                                sensorsAvailable = sensorsAvailable,
                                onCar = { nav.navigate("car") },
                                onGestures = { nav.navigate("gestures") },
                                onFall = { nav.navigate("fall") },
                                onVoice = { nav.navigate("voice") },
                                onChat = { nav.navigate("chat") },
                                gestureCount = demo.gestures.size,
                                devMode = demo.devMode,
                                onTitleTap = demo::onTitleTap,
                                onExitDevMode = { demo.changeDevMode(false) },
                            )
                        }
                        composable("car") { CarScreen(demo) }
                        composable("gestures") { GesturesScreen(demo, onNew = { nav.navigate("gesture_new") }) }
                        composable("gesture_new") {
                            NewGestureScreen { name, _ ->
                                val i = WatchViewModel.NAME_PRESETS.indexOfFirst { it.first == name }
                                nav.navigate("gesture_register/$i")
                            }
                        }
                        composable("gesture_register/{i}") { entry ->
                            val i = entry.arguments?.getString("i")?.toIntOrNull() ?: 0
                            val (name, cmd) = WatchViewModel.NAME_PRESETS[i]
                            RegisterGestureScreen(demo, name, cmd, onDone = { nav.popBackStack("gestures", false) })
                        }
                        composable("voice") { VoiceScreen(viewModel<VoiceViewModel>()) }
                        composable("chat") { ChatScreen() }
                        composable("fall") { FallScreen(demo) }
                    }
                    // 폰에서 시작한 제스처 등록 (워치를 보라는 화면)
                    WatchState.remoteReg?.let { RemoteRegOverlay(it) }
                    // 빛 신호: 누르면 끈다. 진짜 "이리 와"였으면 로봇카에도 멈춤을 보낸다 (찾기 그만)
                    WatchState.beacon?.let { beacon ->
                        BeaconOverlay(beacon, onTap = {
                            Beacon.stop(this@MainActivity)
                            if (!beacon.test) WatchOutService.send(this@MainActivity, CarCommand.STOP)
                        })
                    }
                    WatchState.fall?.let { FallOverlay(it, onOk = demo::cancelFall) }
                    // "괜찮으세요?"를 묻는 동안: 잠금 화면 위에 보이고, 화면을 켜고, 꺼지지 않게 (#138)
                    val asking = WatchState.fall?.phase == FallCoordinator.Phase.ASKING
                    LaunchedEffect(asking) { showOverLockScreen(asking) }
                }
            }
        }
    }

    // ── 내부 도움 함수 ──

    /** 낙상을 묻는 동안만 잠금 화면 위에 보이고 화면을 켠다. 평소에는 보통 앱처럼 둔다 */
    private fun showOverLockScreen(on: Boolean) {
        // 빛 신호가 깜빡이는 동안은 BeaconOverlay가 켠 "화면 켜짐 유지"를 지우지 않는다.
        // 손목을 내렸다 올리면 onStart가 다시 불리는데, 전에는 여기서 그 설정을 지워서 화면이 어두워졌다 (#211)
        if (!on && WatchState.beacon != null) return
        setShowWhenLocked(on)
        setTurnScreenOn(on)
        if (on) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }
}
