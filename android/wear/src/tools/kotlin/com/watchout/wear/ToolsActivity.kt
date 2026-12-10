// "WatchOut 도구" 앱(com.watchout.mobile.tools, #180)의 유일한 화면(액티비티): 화면 이동(navigation)과 빛 신호 오버레이.
// 폰·Firebase 없이 워치 혼자 도는 개발 도구만 있다: 실시간 인식·데이터 모으기(#236)·제스처 녹화·삼성 제스처 수집·빛 신호 테스트.
// 실제 앱(MainActivity)과 같은 워치에 같이 설치된다. 감지 서비스·폰 연결은 이 앱에 없다.
package com.watchout.wear

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.navigation.SwipeDismissableNavHost
import androidx.wear.compose.navigation.composable
import androidx.wear.compose.navigation.rememberSwipeDismissableNavController
import com.watchout.gesture.Gesture
import com.watchout.wear.core.Beacon
import com.watchout.wear.core.WatchState
import com.watchout.wear.ui.BeaconOverlay
import com.watchout.wear.ui.CollectDataScreen
import com.watchout.wear.ui.CollectScreen
import com.watchout.wear.ui.RecognizeScreen
import com.watchout.wear.ui.RecordScreen
import com.watchout.wear.ui.SamsungCollectScreen
import com.watchout.wear.ui.ToolsMenuScreen

/**
 * 도구 앱 화면 구성. 오른쪽으로 밀면 이전 화면으로 돌아간다.
 *
 * menu ─┬─ (빛 신호 테스트)     워치 화면 깜빡임만 켜기 (팔 카메라 실험용, #102)
 *       ├─ recognize           실시간 인식 (규칙 기반 인식기 + 센서 값 보기)
 *       ├─ datacollect         📋 데이터 모으기 (#236): 낙상 시연 시작·표시·끝, PC가 시작한 기록 보기
 *       ├─ collect ─ record/{id}   제스처 녹화: 라벨 고르기 → 녹화 (CSV)
 *       └─ samsung             삼성 유니버설 제스처 수집 (연속 기록)
 *
 * 빛 신호 테스트는 실제 앱과 같은 [Beacon]·[BeaconOverlay]를 쓴다. 로봇카에 명령을 보내지 않고, 누르면 꺼진다
 * (폰이 없으니 "로봇카가 다가오면 꺼짐"은 이 앱에서는 일어나지 않는다).
 */
class ToolsActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                val sensorsAvailable = remember { SensorStreamer.hasMotionSensors(this@ToolsActivity) }
                val nav = rememberSwipeDismissableNavController()
                Box {
                    SwipeDismissableNavHost(navController = nav, startDestination = "menu") {
                        composable("menu") {
                            ToolsMenuScreen(
                                vm = tools(),
                                sensorsAvailable = sensorsAvailable,
                                onBeaconTest = { Beacon.start(this@ToolsActivity, test = true) },
                                onRecognize = { nav.navigate("recognize") },
                                onDataCollect = { nav.navigate("datacollect") },
                                onCollect = { nav.navigate("collect") },
                                onSamsungCollect = { nav.navigate("samsung") },
                            )
                        }
                        composable("recognize") { RecognizeScreen(tools()) }
                        composable("datacollect") { CollectDataScreen() }
                        composable("collect") {
                            CollectScreen(tools(), onPick = { nav.navigate("record/${it.id}") })
                        }
                        composable("record/{id}") { entry ->
                            val label = Gesture.fromId(entry.arguments?.getString("id") ?: Gesture.IDLE.id)
                            RecordScreen(tools(), label)
                        }
                        composable("samsung") { SamsungCollectScreen(tools()) }
                    }
                    // 빛 신호 테스트: 아무 데나 누르면 끈다 (로봇카에 보내는 것은 없다)
                    WatchState.beacon?.let { beacon -> BeaconOverlay(beacon, onTap = { Beacon.stop(this@ToolsActivity) }) }
                }
            }
        }
    }

    override fun onDestroy() {
        // 앱을 닫으면 깜빡임도 멈춘다 (다시 열었을 때 남아 있지 않게)
        if (isFinishing) Beacon.stop(this)
        super.onDestroy()
    }

    // ── 내부 도움 함수 ──

    /**
     * 도구 ViewModel. 화면끼리 같은 것을 나눠 쓰도록 액티비티에 붙인다:
     * 처음 부를 때 만들고, 액티비티가 살아 있는 동안 같은 것을 준다
     */
    @Composable
    private fun tools(): GestureToolViewModel = viewModel(viewModelStoreOwner = this)
}
