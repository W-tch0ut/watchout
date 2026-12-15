// ⚙️ 설정 탭 화면 (#110, #113): 본인 모드 [SettingsScreen]과 보호자 모드 [GuardianSettingsScreen].
// 공통 설정 부품은 SettingsParts.kt, 백업 버튼은 BackupButtons.kt에 있다.

package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.backup.SettingsViewModel
import com.watchout.mobile.dev.DevMode

// ── 본인(피보호자) 모드 설정 ──

/**
 * ⚙️ 설정 탭 (#110, #113): 왼쪽 위에 모드, 구분선으로 나눈 항목: 계정 → 워치 사용 → 보호자 연락처 → 응급 문자 → 튜토리얼 → 백업 → 계정 초기화.
 * 보호자 연락처·응급 문자 화면으로 가기, 워치 사용(#113), 백업 내보내기·불러오기, 튜토리얼 다시 보기, 계정 초기화, 모드 바꾸기·로그아웃.
 */
@Composable
fun SettingsScreen(
    vm: SettingsViewModel,
    user: AppUser,
    onEditName: (String) -> Unit,
    onChangeMode: () -> Unit,
    onSignOut: () -> Unit,
    guardianCount: Int,
    smsReady: Boolean,
    onOpenGuardians: () -> Unit,
    onOpenSms: () -> Unit,
    usesWatch: Boolean,
    onUsesWatch: (Boolean) -> Unit,
    watchConnected: Boolean?,
    carStatus: String,
    carConnected: Boolean,
    onOpenCar: () -> Unit,
    pet: PetEditor,
    onReplayTutorial: () -> Unit,
    onResetDone: () -> Unit,
) {
    var confirmReset by remember { mutableStateOf(false) }
    var tutorialOpen by remember { mutableStateOf(false) }
    val context = LocalContext.current

    SettingsColumn(modeLabel = "피보호자 모드") {
        AccountSection(user, onEditName, onChangeMode, onSignOut)
        HorizontalDivider()
        PetInfoRow(pet)
        HorizontalDivider()

        // 로봇카 연결 (예전 🚗 탭): 눌러서 찾기·연결·끊기
        SettingsRow(title = "🚗 로봇카", status = carStatus, warn = !carConnected, onClick = onOpenCar)
        HorizontalDivider()

        // 스위치 = 워치를 쓰는가 = ✋ 제스처 탭을 보이는가 (#139: 워치 연결하기 화면에서 숨긴 탭을 여기서 다시 켠다)
        SettingsRow(
            title = "⌚ 워치 · ✋ 제스처 탭",
            status = when {
                !usesWatch -> "제스처 탭 숨김 · 켜면 다시 보여요 (지금은 폰 채팅·음성으로 써요)"
                watchConnected == null -> "확인 중…"
                watchConnected -> "워치 연결됨 · 손짓·넘어짐 감지·채팅"
                else -> "⚠ 연결된 워치가 없어요. Galaxy Wearable 앱에서 연결해 주세요"
            },
            warn = usesWatch && watchConnected == false,
            trailing = { Switch(checked = usesWatch, onCheckedChange = onUsesWatch) },
        )
        HorizontalDivider()

        SettingsRow(
            title = "👪 보호자 연락처",
            status = if (guardianCount > 0) "${guardianCount}명 등록됨 · 초대·테스트 알림" else "⚠ 아직 없어요. 응급 때 연락받을 가족을 등록해 주세요",
            warn = guardianCount == 0,
            onClick = onOpenGuardians,
        )
        HorizontalDivider()

        SettingsRow(
            title = "✉️ 응급 문자",
            status = if (smsReady) "이름·주소 설정됨 · 문자 미리보기" else "⚠ 이름과 주소를 적어 주세요",
            warn = !smsReady,
            onClick = onOpenSms,
        )
        HorizontalDivider()

        ChatHistoryRows(pet.name)
        HorizontalDivider()

        // 개발자 모드 (#139·#254): 개발자용 빌드에서 켜져 있을 때만 보인다. 누르면 일반 모드, 돌아오기는 맨 위 "Watch-out" 7번 누르기
        val dev by DevMode.on.collectAsStateWithLifecycle()
        if (dev) {
            SettingsRow(
                title = "🛠 개발자 모드",
                status = "켜짐 · 개발용 버튼(낙상 테스트 등)이 보여요. 눌러서 일반 모드로",
                onClick = { DevMode.set(context, false) },
            )
            HorizontalDivider()
        }

        // 튜토리얼: 누르면 항목이 펼쳐진다
        SettingsRow(
            title = "📖 튜토리얼",
            status = "처음 설정 안내와 도움말",
            onClick = { tutorialOpen = !tutorialOpen },
            arrow = if (tutorialOpen) "⌃" else "⌄",
        )
        if (tutorialOpen) {
            Column(Modifier.padding(start = 16.dp, bottom = 8.dp)) {
                TextButton(onClick = onReplayTutorial) { Text("• 튜토리얼 처음부터 다시 보기") }
                TextButton(onClick = { SamsungGuidePrefs.setHidden(context, false) }) {
                    Text("• 갤럭시 낙상 감지 안내 다시 보기 (보호자 연락처 화면)")
                }
            }
        }
        HorizontalDivider()

        Column(Modifier.padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("💾 백업", style = MaterialTheme.typography.titleMedium)
            Text(
                "내 제스처(워치), 보호자 연락처, 응급 문자 내용을 비밀번호로 잠근 파일 하나로 저장해요. " +
                    "폰이나 워치를 바꿨을 때 불러오면 그대로 돌아와요.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            BackupButtons(vm, allowExport = true)
        }
        HorizontalDivider()

        AccountResetSection(
            description = "보호자 연락처, 응급 문자, 워치 제스처, 채팅 기록을 모두 지우고 처음 설정부터 다시 해요. " +
                "로그인과 모드는 그대로예요. 되돌릴 수 없으니 먼저 백업을 권해요.",
            onClick = { confirmReset = true },
        )
    }

    if (confirmReset) {
        ResetConfirmDialog(
            user = user,
            what = "보호자 연락처, 응급 문자, 워치 제스처, 채팅 기록이 모두 지워져요.",
            onConfirm = {
                confirmReset = false
                vm.reset(onDone = onResetDone)
            },
            onCancel = { confirmReset = false },
        )
    }
}

// ── 보호자 모드 설정 ──

/**
 * 보호자 모드 ⚙️ 설정 (#113). 피보호자 모드와 같은 모양으로 계정(이름·모드 바꾸기·로그아웃)과 채팅 기록을 다룬다.
 */
@Composable
fun GuardianSettingsScreen(
    user: AppUser,
    onEditName: (String) -> Unit,
    onChangeMode: () -> Unit,
    onSignOut: () -> Unit,
    pet: PetEditor,
    onReplayTutorial: () -> Unit,
    onReset: () -> Unit,
    family: @Composable () -> Unit = {},
) {
    var confirmReset by remember { mutableStateOf(false) }
    SettingsColumn(modeLabel = "보호자 모드") {
        AccountSection(user, onEditName, onChangeMode, onSignOut)
        HorizontalDivider()
        family()
        HorizontalDivider()
        PetInfoRow(pet) // 가족(환자)이 정한 로봇카 이름·사진 (보기만)
        HorizontalDivider()
        ChatHistoryRows(pet.name)
        HorizontalDivider()
        SettingsRow(title = "📖 튜토리얼", status = "보호자 모드 안내를 다시 봐요", onClick = onReplayTutorial)
        HorizontalDivider()
        AccountResetSection(
            description = "가족 연결을 끊고 채팅 기록을 지운 뒤, 처음 안내부터 다시 해요. 로그인과 모드는 그대로예요.",
            onClick = { confirmReset = true },
        )
    }
    if (confirmReset) {
        ResetConfirmDialog(
            user = user,
            what = "연결된 가족과의 연결이 끊기고 채팅 기록이 지워져요.",
            onConfirm = {
                confirmReset = false
                onReset()
            },
            onCancel = { confirmReset = false },
        )
    }
}
