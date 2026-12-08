// 보호자 모드 첫 실행 튜토리얼 화면 (#113): 가족 연결 · 알림 권한 · 채팅 안내.

package com.watchout.mobile.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/** 보호자 모드 튜토리얼 단계 (#113) */
enum class GuardianStep(val title: String, val guide: String) {
    WELCOME("보호자 모드에 오신 걸 환영해요", "가족이 넘어지면 로봇카가 확인하고, 이 폰으로 바로 알려 드려요."),
    FAMILY("가족 연결", "가족(환자) 폰의 WatchOut에 뜬 6자리 초대 코드를 받아 입력하면 연결돼요. 한 가족만 연결할 수 있어요."),
    ALERTS("응급 알림 받기", "가족이 넘어지고 로봇카 카메라로 확인되면 알림이 와요. 앱이 꺼져 있어도, 워치를 차고 있으면 워치에도 와요."),
    CHAT("로봇카에게 가족 상태 묻기", "💬 채팅에서 로봇카에게 '엄마 지금 괜찮아?'처럼 물어보면, 로봇카가 지금 가족 곁의 상태를 알려줘요."),
}

/**
 * 보호자 모드 처음 화면 튜토리얼 (#113). 가족 연결은 실제 연결 화면([family])에서 직접 한다.
 * 연결은 나중에 ⚙️ 설정에서도 할 수 있어 건너뛸 수 있다.
 */
@Composable
fun GuardianOnboardingScreen(linked: Boolean, family: @Composable () -> Unit, onFinish: () -> Unit) {
    var index by rememberSaveable { mutableIntStateOf(0) }
    val step = GuardianStep.entries[index]
    val last = index == GuardianStep.entries.lastIndex
    val notify = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }

    Scaffold(
        topBar = {
            Surface(tonalElevation = 3.dp) {
                Column(Modifier.fillMaxWidth().statusBarsPadding().padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    LinearProgressIndicator(progress = { (index + 1f) / GuardianStep.entries.size }, modifier = Modifier.fillMaxWidth())
                    Text("${index + 1}/${GuardianStep.entries.size} · ${step.title}", style = MaterialTheme.typography.titleLarge)
                    Text(step.guide, style = MaterialTheme.typography.bodyMedium)
                }
            }
        },
        bottomBar = {
            Surface(tonalElevation = 3.dp) {
                Row(Modifier.fillMaxWidth().navigationBarsPadding().padding(12.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (index > 0) TextButton(onClick = { index-- }) { Text("이전") }
                    Spacer(Modifier.weight(1f))
                    if (step == GuardianStep.FAMILY && !linked) TextButton(onClick = { index++ }) { Text("나중에 연결") }
                    Button(
                        onClick = { if (last) onFinish() else index++ },
                        enabled = step != GuardianStep.FAMILY || linked,
                    ) { Text(if (last) "시작하기" else "다음") }
                }
            }
        },
    ) { inner ->
        Column(
            Modifier.padding(inner).fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            when (step) {
                GuardianStep.WELCOME -> Text(
                    "• 가족 연결\n• 응급 알림 받기\n• 로봇카에게 가족 상태 묻기\n\n순서대로 안내해 드릴게요.",
                    style = MaterialTheme.typography.bodyLarge,
                )
                GuardianStep.FAMILY -> family()
                GuardianStep.ALERTS -> {
                    Text("알림을 받으려면 알림 권한을 허용해 주세요.", style = MaterialTheme.typography.bodyLarge)
                    OutlinedButton(onClick = {
                        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) notify.launch(Manifest.permission.POST_NOTIFICATIONS)
                    }) { Text("알림 허용하기") }
                    Text("알림이 오면 🔔 알림 탭에 사진과 시각이 함께 남아요.", style = MaterialTheme.typography.bodyMedium)
                }
                GuardianStep.CHAT -> Text(
                    "예) '지금 뭐 하고 있어?', '엄마 괜찮아?'\n\n로봇카가 가족 곁에서 본 상태를 알려줘요. " +
                        "가족 폰에는 '보호자님이 상태를 확인했어요'라고 남아요. 보호자는 로봇카를 움직일 수는 없어요.",
                    style = MaterialTheme.typography.bodyLarge,
                )
            }
        }
    }
}
