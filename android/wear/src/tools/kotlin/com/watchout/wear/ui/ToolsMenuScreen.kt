// "WatchOut 도구" 앱(src/tools, #180)의 첫 화면: 폰 없이 되는 개발 도구 목록.
// 빛 신호 테스트·실시간 인식·데이터 모으기(PC 연동 연속 기록, #236)·제스처 녹화·삼성 제스처 수집·찬 손. (예전에는 실제 앱의 개발자 모드 메뉴에 있었다)
package com.watchout.wear.ui

import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import com.watchout.gesture.WearingHand
import com.watchout.wear.GestureToolViewModel

/**
 * 도구 앱 메뉴. 개발자 모드 7번 누르기 없이 바로 보인다 (이 앱 자체가 개발용이다).
 * 찬 손은 이 앱 안에서만 쓰인다 (실제 앱의 찬 손 설정과는 저장소가 따로다).
 */
@Composable
fun ToolsMenuScreen(
    vm: GestureToolViewModel,
    sensorsAvailable: Boolean,
    onBeaconTest: () -> Unit,
    onRecognize: () -> Unit,
    onDataCollect: () -> Unit,
    onCollect: () -> Unit,
    onSamsungCollect: () -> Unit,
) {
    ListScreen {
        item { Text("WatchOut 도구", style = MaterialTheme.typography.title3) }
        item { Text("폰 없이 쓰는 개발 도구", style = MaterialTheme.typography.caption2, color = Color.Gray) }
        if (!sensorsAvailable) {
            item { Text("⚠ 가속도·자이로 센서가 없어요", color = WarnPink, textAlign = TextAlign.Center) }
        }
        item {
            // 팔 카메라가 몇 m까지 워치 깜빡임을 찾는지 실험할 때 쓴다 (#102). 로봇카 연결 없이 된다
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("💡 빛 신호 테스트") },
                secondaryLabel = { Text("화면 깜빡임만 · 누르면 끔 · 팔 카메라 실험") },
                onClick = onBeaconTest,
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("실시간 인식") },
                secondaryLabel = { Text("제스처를 하면 이름을 알려줘요") },
                onClick = onRecognize,
                enabled = sensorsAvailable,
            )
        }
        item {
            // PC 도구(tools/collect)와 같이 쓰는 연속 기록 (#236). 낙상 시연은 워치에서 바로 시작한다
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("📋 데이터 모으기") },
                secondaryLabel = { Text("낙상 시연 · PC 연동 연속 기록") },
                onClick = onDataCollect,
                enabled = sensorsAvailable,
            )
        }
        item {
            // 예전 이름 "데이터 모으기". 새 연속 기록(📋)과 헷갈리지 않게 이름만 바꿨다 (#236)
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("제스처 녹화") },
                secondaryLabel = { Text("AI 학습용 2.5초 녹화") },
                onClick = onCollect,
                enabled = sensorsAvailable,
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("삼성 제스처 수집") },
                secondaryLabel = { Text("유니버설 제스처 센서 기록") },
                onClick = onSamsungCollect,
                enabled = sensorsAvailable,
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("착용: ${if (vm.hand == WearingHand.LEFT) "왼손" else "오른손"}") },
                secondaryLabel = { Text("눌러서 바꾸기") },
                onClick = vm::toggleHand,
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
    }
}
