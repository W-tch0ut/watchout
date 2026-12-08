package com.watchout.wear

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.navigation.SwipeDismissableNavHost
import androidx.wear.compose.navigation.composable
import androidx.wear.compose.navigation.rememberSwipeDismissableNavController
import com.watchout.gesture.CarCommand
import com.watchout.gesture.Gesture
import com.watchout.wear.demo.Beacon
import com.watchout.wear.demo.DemoState
import com.watchout.wear.demo.DemoViewModel
import com.watchout.wear.demo.FallUi
import com.watchout.wear.demo.PhoneLink
import com.watchout.wear.demo.WatchOutService
import com.watchout.wear.ui.BeaconOverlay
import com.watchout.wear.ui.CarScreen
import com.watchout.wear.ui.ChatScreen
import com.watchout.wear.ui.CollectScreen
import com.watchout.wear.ui.FallOverlay
import com.watchout.wear.ui.FallScreen
import com.watchout.wear.ui.GesturesScreen
import com.watchout.wear.ui.MenuScreen
import com.watchout.wear.ui.NewGestureScreen
import com.watchout.wear.ui.RecognizeScreen
import com.watchout.wear.ui.RecordScreen
import com.watchout.wear.ui.RegisterGestureScreen
import com.watchout.wear.ui.RemoteRegOverlay
import com.watchout.wear.ui.SamsungCollectScreen
import com.watchout.wear.ui.VoiceScreen
import com.watchout.wear.voice.VoiceViewModel

/**
 * 화면 구성. 오른쪽으로 밀면 이전 화면으로 돌아간다.
 *
 * menu ─┬─ car                 로봇카 연결 상태, 최근 기록 (연결은 폰 앱)  (사용자)
 *       ├─ gestures ─ gesture_new ─ gesture_register/{i}   내 제스처 목록 (등록은 폰 앱, 워치 등록은 개발자 모드)
 *       ├─ voice               음성 명령 (누른 채로 말하기, #69)       (사용자)
 *       ├─ fall                낙상 감지 켜기·테스트                    (개발자 모드)
 *       ├─ (빛 신호 테스트)     워치 화면 깜빡임만 켜기 (팔 카메라 실험용, #102) (개발자 모드)
 *       ├─ recognize           실시간 인식                            (개발자 모드)
 *       ├─ collect ─ record/{id}   라벨 고르기 → 녹화                 (개발자 모드)
 *       └─ samsung            삼성 유니버설 제스처 수집               (개발자 모드)
 *
 * "이리 와"를 보낸 뒤의 빛 신호([BeaconOverlay], #102), 낙상 의심·결과([FallOverlay])와 폰에서 시작한 제스처 등록([RemoteRegOverlay])은 어느 화면에 있든 위에 덮어서 보여준다.
 */
class MainActivity : ComponentActivity() {
    /** 개발 도구 ViewModel. 처음 부를 때 만들고, 액티비티가 살아 있는 동안 같은 것을 준다 */
    @Composable
    private fun tools(): GestureToolViewModel = viewModel(viewModelStoreOwner = this)

    /** 낙상을 묻는 동안만 잠금 화면 위에 보이고 화면을 켠다. 평소에는 보통 앱처럼 둔다 */
    private fun showOverLockScreen(on: Boolean) {
        // 빛 신호가 깜빡이는 동안은 BeaconOverlay가 켠 "화면 켜짐 유지"를 지우지 않는다.
        // 손목을 내렸다 올리면 onStart가 다시 불리는데, 전에는 여기서 그 설정을 지워서 화면이 어두워졌다
        if (!on && DemoState.beacon != null) return
        setShowWhenLocked(on)
        setTurnScreenOn(on)
        if (on) {
            window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        } else {
            window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    // 이미 만들어진 화면을 앞으로 가져올 때(전체 화면 알림·감지 서비스)도 잠금 화면 설정을 다시 맞춘다.
    // Compose의 LaunchedEffect는 화면이 보이기 전에 늦게 돌 수 있어서 여기서 먼저 한다
    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        showOverLockScreen(DemoState.fall?.phase == FallUi.Phase.ASKING)
    }

    override fun onStart() {
        super.onStart()
        showOverLockScreen(DemoState.fall?.phase == FallUi.Phase.ASKING)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        // 낙상 알림의 전체 화면 팝업으로 열렸을 때, 첫 화면부터 잠금 화면 위에 보이게 (#138)
        if (DemoState.fall?.phase == FallUi.Phase.ASKING) showOverLockScreen(true)
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                val demo: DemoViewModel = viewModel()
                // 개발 도구 ViewModel은 개발자 화면에서만 만든다 (센서 기록기 준비·폴더 읽기가 있어서).
                // 화면끼리 같은 것을 나눠 쓰도록 액티비티에 붙인다
                val sensorsAvailable = remember { SensorStreamer.hasMotionSensors(this@MainActivity) }
                // 화면이 다시 보일 때, 그리고 어디서든 제스처가 바뀌었을 때 목록을 파일에서 다시 읽는다
                LifecycleResumeEffect(DemoState.gesturesVersion) {
                    demo.refreshGestures()
                    onPauseOrDispose { }
                }
                // 화면이 보일 때: 폰이 알려준 로봇카 상태를 읽고, 막혔던 감지 시작을 하고, 제스처 목록을 폰에 올린다
                LifecycleResumeEffect(Unit) {
                    PhoneLink.onAppOpened(this@MainActivity)
                    onPauseOrDispose { }
                }
                val nav = rememberSwipeDismissableNavController()
                Box {
                    SwipeDismissableNavHost(navController = nav, startDestination = "menu") {
                        composable("menu") {
                            MenuScreen(
                                sensorsAvailable = sensorsAvailable,
                                tools = if (demo.devMode) tools() else null,
                                onRecognize = { nav.navigate("recognize") },
                                onCollect = { nav.navigate("collect") },
                                onSamsungCollect = { nav.navigate("samsung") },
                                onCar = { nav.navigate("car") },
                                onGestures = { nav.navigate("gestures") },
                                onFall = { nav.navigate("fall") },
                                onVoice = { nav.navigate("voice") },
                                onChat = { nav.navigate("chat") },
                                onBeaconTest = { Beacon.start(this@MainActivity, test = true) },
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
                                val i = DemoViewModel.NAME_PRESETS.indexOfFirst { it.first == name }
                                nav.navigate("gesture_register/$i")
                            }
                        }
                        composable("gesture_register/{i}") { entry ->
                            val i = entry.arguments?.getString("i")?.toIntOrNull() ?: 0
                            val (name, cmd) = DemoViewModel.NAME_PRESETS[i]
                            RegisterGestureScreen(demo, name, cmd, onDone = { nav.popBackStack("gestures", false) })
                        }
                        composable("voice") { VoiceScreen(viewModel<VoiceViewModel>()) }
                        composable("chat") { ChatScreen() }
                        composable("fall") { FallScreen(demo) }
                        composable("samsung") { SamsungCollectScreen(tools()) }
                        composable("recognize") { RecognizeScreen(tools()) }
                        composable("collect") {
                            CollectScreen(tools(), onPick = { nav.navigate("record/${it.id}") })
                        }
                        composable("record/{id}") { entry ->
                            val label = Gesture.fromId(entry.arguments?.getString("id") ?: Gesture.IDLE.id)
                            RecordScreen(tools(), label)
                        }
                    }
                    // 폰에서 시작한 제스처 등록 (워치를 보라는 화면)
                    DemoState.remoteReg?.let { RemoteRegOverlay(it) }
                    // 빛 신호: 누르면 끈다. 진짜 "이리 와"였으면 로봇카에도 멈춤을 보낸다 (찾기 그만)
                    DemoState.beacon?.let { beacon ->
                        BeaconOverlay(beacon, onTap = {
                            Beacon.stop(this@MainActivity)
                            if (!beacon.test) WatchOutService.send(this@MainActivity, CarCommand.STOP)
                        })
                    }
                    DemoState.fall?.let { FallOverlay(it, onOk = demo::cancelFall) }
                    // "괜찮으세요?"를 묻는 동안: 잠금 화면 위에 보이고, 화면을 켜고, 꺼지지 않게 (#138)
                    val asking = DemoState.fall?.phase == FallUi.Phase.ASKING
                    LaunchedEffect(asking) { showOverLockScreen(asking) }
                }
            }
        }
    }
}
