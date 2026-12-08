// 본인(환자) 첫 실행 튜토리얼 화면 (#110, #113): 단계 안내 + 실제 탭 화면 + 이전·건너뛰기·다음.
// 첫 인사(백업 불러오기)와 워치 사용 고르기 단계 화면도 여기 있다.

package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.watchout.mobile.backup.SettingsViewModel
import com.watchout.mobile.car.WatchRepository
import com.watchout.mobile.onboarding.OnboardingFacts
import com.watchout.mobile.onboarding.OnboardingRules
import com.watchout.mobile.onboarding.OnboardingStep
import kotlinx.coroutines.delay

/**
 * 첫 실행 튜토리얼 (#110). 위에는 단계 안내, 가운데는 **실제 탭 화면**([content]), 아래는 이전·건너뛰기·다음.
 * 안내만 읽고 넘기는 게 아니라 그 화면에서 직접 등록해 보게 한다.
 * 보호자·응급 문자는 마쳐야 [다음]이 켜진다 ([OnboardingRules.blocker]).
 */
@Composable
fun OnboardingScreen(
    facts: OnboardingFacts,
    settingsVm: SettingsViewModel,
    watch: WatchRepository,
    onChooseWatch: (Boolean) -> Unit,
    onFinish: () -> Unit,
    linkContent: @Composable () -> Unit,
    carSetup: @Composable () -> Unit,
    content: @Composable (PatientTab) -> Unit,
) {
    var stepName by rememberSaveable { mutableStateOf(OnboardingStep.WELCOME.name) }
    val step = OnboardingStep.valueOf(stepName)
    val blocker = OnboardingRules.blocker(step, facts)
    val next = OnboardingRules.next(step, facts.usesWatch)
    val (pos, total) = OnboardingRules.position(step, facts.usesWatch)
    val alreadySetUp = OnboardingRules.blocker(OnboardingStep.GUARDIANS, facts) == null &&
        OnboardingRules.blocker(OnboardingStep.SMS, facts) == null
    // 다음 단계로, 마지막이면 끝내기 ([건너뛰기]와 [다음]이 같이 쓴다)
    val goNext = { if (next == null) onFinish() else stepName = next.name }

    Scaffold(
        topBar = {
            Surface(tonalElevation = 3.dp) {
                Column(
                    Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 16.dp, vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    LinearProgressIndicator(
                        progress = { pos.toFloat() / total },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Text("$pos/$total · ${step.title}", style = MaterialTheme.typography.titleLarge)
                    Text(step.guide, style = MaterialTheme.typography.bodyMedium)
                }
            }
        },
        bottomBar = {
            Surface(tonalElevation = 3.dp) {
                Column(Modifier.fillMaxWidth().navigationBarsPadding().padding(12.dp)) {
                    if (blocker != null) {
                        Text("⚠ $blocker", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OnboardingRules.previous(step, facts.usesWatch)?.let { prev ->
                            TextButton(onClick = { stepName = prev.name }) { Text("이전") }
                        }
                        Spacer(Modifier.weight(1f))
                        if (OnboardingRules.canSkip(step)) {
                            TextButton(onClick = goNext) { Text("건너뛰기") }
                        }
                        Button(
                            onClick = goNext,
                            enabled = blocker == null,
                        ) { Text(if (next == null) "시작하기 🎉" else "다음") }
                    }
                }
            }
        },
    ) { inner ->
        // 각 탭 화면이 화면 가장자리 여백을 스스로 넣으므로, 위아래 안내 높이만큼은 이미 썼다고 알려 준다
        Box(Modifier.padding(inner).consumeWindowInsets(inner)) {
            when (step) {
                OnboardingStep.WELCOME -> WelcomeStep(settingsVm, alreadySetUp, onFinish)
                OnboardingStep.WATCH -> WatchStep(facts.usesWatch, watch, onChooseWatch)
                OnboardingStep.GUARDIANS -> content(PatientTab.GUARDIANS)
                OnboardingStep.LINK -> linkContent()
                OnboardingStep.SMS -> content(PatientTab.SMS)
                OnboardingStep.CAR -> carSetup()
                OnboardingStep.GESTURES -> content(PatientTab.GESTURES)
                OnboardingStep.CHAT -> content(PatientTab.CHAT)
            }
        }
    }
}

// ── 단계 화면 (탭 화면을 쓰지 않는 단계) ──

/** 첫 인사: 진행 순서, 이미 설정된 계정이면 바로 시작, 백업 불러오기 */
@Composable
private fun WelcomeStep(settingsVm: SettingsViewModel, alreadySetUp: Boolean, onFinish: () -> Unit) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("이렇게 진행해요", style = MaterialTheme.typography.titleMedium)
        Text(
            "• ⌚ 워치를 쓰는지 고르기\n• 👪 보호자 등록 (필수)\n• 🔗 보호자 앱 연결 (초대 코드)\n• ✉ 응급 문자 (필수)\n• 🚗 로봇카 연결 (건너뛰기 가능)\n" +
                "• ✋ 내 제스처 (워치를 쓰면, 건너뛰기 가능)\n• 💬 멍멍이와 대화\n\n" +
                "각 단계에서 실제 화면이 열려요. 직접 등록하고 [다음]을 눌러 주세요.",
            style = MaterialTheme.typography.bodyMedium,
        )
        if (alreadySetUp) {
            Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("✅ 이 계정은 보호자와 응급 문자가 이미 설정돼 있어요.")
                    OutlinedButton(onClick = onFinish, modifier = Modifier.fillMaxWidth()) { Text("튜토리얼 건너뛰고 바로 시작") }
                }
            }
        }
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("📱 폰이나 워치를 바꾸셨나요?", style = MaterialTheme.typography.titleMedium)
                Text(
                    "예전에 만든 백업 파일이 있으면 불러와서 제스처·보호자·응급 문자를 한 번에 되살릴 수 있어요.",
                    style = MaterialTheme.typography.bodyMedium,
                )
                BackupButtons(settingsVm, allowExport = false)
            }
        }
    }
}

/**
 * 워치를 쓰는지 고르기 (#113). 쓴다면 워치 앱 설치 방법과 **지금 연결·설치 상태**를 3초마다 확인해 보여준다.
 * 설치가 안 돼 있어도 넘어갈 수는 있다 (나중에 설치해도 된다). 고르는 것만 필수.
 */
@Composable
private fun WatchStep(usesWatch: Boolean?, watch: WatchRepository, onChoose: (Boolean) -> Unit) {
    var connected by rememberSaveable { mutableStateOf<Boolean?>(null) }
    var installed by rememberSaveable { mutableStateOf<Boolean?>(null) }
    LaunchedEffect(usesWatch) {
        while (usesWatch == true) {
            connected = watch.isWatchConnected()
            installed = connected == true && watch.isWatchAppInstalled()
            delay(WATCH_CHECK_MS)
        }
    }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(true to "⌚ 워치를 써요", false to "워치 없이 쓸게요").forEach { (value, label) ->
                if (usesWatch == value) {
                    Button(onClick = { onChoose(value) }, modifier = Modifier.weight(1f)) { Text("✓ $label") }
                } else {
                    OutlinedButton(onClick = { onChoose(value) }, modifier = Modifier.weight(1f)) { Text(label) }
                }
            }
        }
        when (usesWatch) {
            true -> Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("워치 앱 설치하기", style = MaterialTheme.typography.titleMedium)
                    Text(
                        "1. Galaxy Wearable 앱으로 워치를 이 폰과 연결해요.\n" +
                            "2. 워치에 WatchOut 앱을 설치해요. (지금은 개발용이라 팀 PC에서 설치해요)\n" +
                            "3. 워치에서 WatchOut 앱을 한 번 열고, 권한을 허용해요.",
                        style = MaterialTheme.typography.bodyMedium,
                    )
                    Text(
                        when (connected) {
                            null -> "확인 중…"
                            false -> "⚠ 연결된 워치가 없어요"
                            true -> "✅ 워치 연결됨"
                        },
                    )
                    if (connected == true) {
                        Text(if (installed == true) "✅ 워치 앱 설치됨" else "⚠ 워치에 WatchOut 앱이 아직 없어요 (나중에 설치해도 돼요)")
                    }
                }
            }
            false -> Card(Modifier.fillMaxWidth()) {
                Text(
                    "괜찮아요! 💬 채팅 탭에서 글자나 🎤 목소리로 '이리 와', '휴대폰 가져다줘'처럼 말하면 로봇카가 움직여요.\n" +
                        "워치 넘어짐 감지는 쓸 수 없으니, 넘어지면 채팅으로 '도와줘'라고 말해 주세요.",
                    style = MaterialTheme.typography.bodyMedium,
                    modifier = Modifier.padding(16.dp),
                )
            }
            null -> Unit
        }
    }
}

/** 워치 연결·앱 설치 상태를 다시 확인하는 간격 */
private const val WATCH_CHECK_MS = 3_000L
