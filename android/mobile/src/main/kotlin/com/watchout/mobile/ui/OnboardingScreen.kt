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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import com.watchout.mobile.backup.SettingsViewModel
import com.watchout.mobile.onboarding.OnboardingFacts
import com.watchout.mobile.onboarding.OnboardingRules
import com.watchout.mobile.onboarding.OnboardingStep

/**
 * 첫 실행 튜토리얼 (#110). 위에는 단계 안내, 가운데는 **실제 탭 화면**([content]), 아래는 이전·건너뛰기·다음.
 * 안내만 읽고 넘기는 게 아니라 그 화면에서 직접 등록해 보게 한다.
 * 보호자·응급 문자는 마쳐야 [다음]이 켜진다 ([OnboardingRules.blocker]).
 */
@Composable
fun OnboardingScreen(
    facts: OnboardingFacts,
    settingsVm: SettingsViewModel,
    onFinish: () -> Unit,
    content: @Composable (PatientTab) -> Unit,
) {
    var stepName by rememberSaveable { mutableStateOf(OnboardingStep.WELCOME.name) }
    val step = OnboardingStep.valueOf(stepName)
    val blocker = OnboardingRules.blocker(step, facts)
    val next = OnboardingRules.next(step)
    val alreadySetUp = OnboardingRules.blocker(OnboardingStep.GUARDIANS, facts) == null &&
        OnboardingRules.blocker(OnboardingStep.SMS, facts) == null

    Scaffold(
        topBar = {
            Surface(tonalElevation = 3.dp) {
                Column(
                    Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 16.dp, vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    LinearProgressIndicator(
                        progress = { (step.ordinal + 1f) / OnboardingStep.entries.size },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Text(step.title, style = MaterialTheme.typography.titleLarge)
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
                        OnboardingRules.previous(step)?.let { prev ->
                            TextButton(onClick = { stepName = prev.name }) { Text("이전") }
                        }
                        Spacer(Modifier.weight(1f))
                        if (OnboardingRules.canSkip(step)) {
                            TextButton(onClick = { if (next == null) onFinish() else stepName = next.name }) { Text("건너뛰기") }
                        }
                        Button(
                            onClick = { if (next == null) onFinish() else stepName = next.name },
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
                OnboardingStep.GUARDIANS -> content(PatientTab.GUARDIANS)
                OnboardingStep.SMS -> content(PatientTab.SMS)
                OnboardingStep.CAR -> content(PatientTab.CAR)
                OnboardingStep.GESTURES -> content(PatientTab.GESTURES)
            }
        }
    }
}

@Composable
private fun WelcomeStep(settingsVm: SettingsViewModel, alreadySetUp: Boolean, onFinish: () -> Unit) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("이렇게 진행해요", style = MaterialTheme.typography.titleMedium)
        Text(
            "1. 👪 보호자 등록 (필수)\n2. ✉️ 응급 문자 (필수)\n3. 🚗 로봇카 연결 (건너뛰기 가능)\n4. ✋ 내 제스처 (건너뛰기 가능)\n\n" +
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
