// ⚙️ 설정 화면 공통 부품 (#110, #113): 화면 틀·한 줄 항목·계정·계정 초기화,
// 로봇카 정보(사진·이름, [PetEditor]), 채팅 기록 내보내기·지우기. 본인·보호자 모드 설정이 같이 쓴다.

package com.watchout.mobile.ui

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.chat.ChatHub
import com.watchout.mobile.chat.PetProfile
import com.watchout.mobile.safety.SafetyPhrase
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.format.DateTimeFormatter

// ── 화면 틀과 한 줄 항목 ──

/** 설정 화면 틀: 왼쪽 위에 지금 모드, 아래로 구분선으로 나눈 항목들 */
@Composable
internal fun SettingsColumn(modeLabel: String, content: @Composable () -> Unit) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 12.dp),
    ) {
        Text(modeLabel, style = MaterialTheme.typography.headlineSmall, modifier = Modifier.padding(bottom = 8.dp))
        HorizontalDivider()
        content()
    }
}

/** 설정 한 줄: 제목 + 설명 (+ 오른쪽 스위치나 ›) */
@Composable
internal fun SettingsRow(
    title: String,
    status: String,
    warn: Boolean = false,
    onClick: (() -> Unit)? = null,
    arrow: String = "›",
    trailing: (@Composable () -> Unit)? = null,
) {
    val rowModifier = if (onClick != null) Modifier.fillMaxWidth().clickable(onClick = onClick) else Modifier.fillMaxWidth()
    Row(rowModifier.padding(vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            Text(
                status,
                style = MaterialTheme.typography.bodySmall,
                color = if (warn) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        when {
            trailing != null -> trailing()
            onClick != null -> Text(arrow, style = MaterialTheme.typography.headlineSmall)
        }
    }
}

// ── 계정 ──

/** 계정: 이름(수정), 이메일, [모드 바꾸기] [로그아웃] */
@Composable
internal fun AccountSection(user: AppUser, onEditName: (String) -> Unit, onChangeMode: () -> Unit, onSignOut: () -> Unit) {
    var editing by remember { mutableStateOf(false) }
    Column(Modifier.padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text("👤 계정", style = MaterialTheme.typography.titleMedium)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(user.shownName, style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
            TextButton(onClick = { editing = true }) { Text("이름 수정") }
        }
        Text(user.email ?: "(이메일 없음)", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = onChangeMode) { Text("모드 바꾸기") }
            OutlinedButton(onClick = onSignOut) { Text("로그아웃") }
        }
    }
    if (editing) {
        NameEditDialog(
            initial = user.shownName,
            onSave = {
                editing = false
                onEditName(it)
            },
            onCancel = { editing = false },
        )
    }
}

/** "⚠️ 계정 초기화" 항목: 무엇이 지워지는지 [description]과 [계정 초기화] 버튼 */
@Composable
internal fun AccountResetSection(description: String, onClick: () -> Unit) {
    Column(Modifier.padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("⚠️ 계정 초기화", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.error)
        Text(
            description,
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        OutlinedButton(onClick = onClick, modifier = Modifier.fillMaxWidth()) {
            Text("계정 초기화", color = MaterialTheme.colorScheme.error)
        }
    }
}

/** 계정 초기화 확인 창 (#113): 이름이 든 문장을 따라 써야 초기화된다 */
@Composable
internal fun ResetConfirmDialog(user: AppUser, what: String, onConfirm: () -> Unit, onCancel: () -> Unit) {
    TypedConfirmDialog(
        title = "정말 계정을 초기화할까요?",
        message = "$what 되돌릴 수 없어요.",
        phrase = SafetyPhrase.accountReset(user.shownName),
        confirmLabel = "초기화",
        onConfirm = onConfirm,
        onDismiss = onCancel,
    )
}

// ── 로봇카 정보 (사진·이름) ──

/**
 * 로봇카 정보를 바꾸는 방법. 보호자는 바꿀 수 없다([editable] false): 가족(환자)이 정한 것을 본다.
 */
class PetEditor(
    val name: String,
    val image: ImageBitmap?,
    val editable: Boolean,
    val onRename: (String) -> Unit = {},
    /** 사진 바꾸기 (사진 읽기·줄이기는 메인 스레드 밖에서, #216). 실패하면 false */
    val onPhoto: suspend (Uri) -> Boolean = { false },
    val onClearPhoto: () -> Unit = {},
)

/** 로봇카 정보: 프로필 사진과 이름. 누르면 바꾸는 창 (#113) */
@Composable
internal fun PetInfoRow(pet: PetEditor) {
    var open by remember { mutableStateOf(false) }
    Row(
        Modifier.fillMaxWidth().clickable { open = true }.padding(vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        PetAvatarView(pet.image, size = 48.dp)
        Column(Modifier.weight(1f).padding(start = 12.dp)) {
            Text("로봇카 정보", style = MaterialTheme.typography.titleMedium)
            Text(
                pet.name + if (pet.editable) " · 눌러서 사진·이름 바꾸기" else " · 가족이 정한 이름과 사진",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Text("›", style = MaterialTheme.typography.headlineSmall)
    }
    if (open) PetInfoDialog(pet, onClose = { open = false })
}

@Composable
private fun PetInfoDialog(pet: PetEditor, onClose: () -> Unit) {
    var name by remember { mutableStateOf(pet.name) }
    var failed by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) scope.launch { failed = !pet.onPhoto(uri) }
    }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("로봇카 정보") },
        text = {
            Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
                PetAvatarView(pet.image, size = 96.dp)
                if (pet.editable) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }) {
                            Text("사진 바꾸기")
                        }
                        if (pet.image != null) TextButton(onClick = pet.onClearPhoto) { Text("기본 그림") }
                    }
                    if (failed) Text("사진을 열 수 없어요. 다른 사진을 골라 주세요", color = MaterialTheme.colorScheme.error)
                    OutlinedTextField(
                        value = name,
                        onValueChange = { name = it.take(PetProfile.MAX_NAME) },
                        label = { Text("이름") },
                        singleLine = true,
                    )
                } else {
                    Text(pet.name, style = MaterialTheme.typography.titleMedium)
                    Text("이름과 사진은 가족(환자) 폰에서 바꿀 수 있어요.", style = MaterialTheme.typography.bodySmall)
                }
            }
        },
        confirmButton = {
            TextButton(onClick = {
                if (pet.editable && name.isNotBlank() && name.trim() != pet.name) pet.onRename(name)
                onClose()
            }) { Text(if (pet.editable) "저장" else "닫기") }
        },
        dismissButton = { if (pet.editable) TextButton(onClick = onClose) { Text("취소") } },
    )
}

// ── 채팅 기록 ──

/** 채팅 기록: 내보내기(글자 파일) · 지우기 (#113) */
@Composable
internal fun ChatHistoryRows(petName: String) {
    val context = LocalContext.current
    var confirmClear by remember { mutableStateOf(false) }
    var done by remember { mutableStateOf<String?>(null) }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/plain")) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        done = runCatching {
            context.contentResolver.openOutputStream(uri, "wt")!!.use {
                it.write(ChatHub.exportText(petName).toByteArray(Charsets.UTF_8))
            }
            "채팅 기록을 저장했어요."
        }.getOrElse { "저장하지 못했어요." }
    }
    Column(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("💬 채팅 기록", style = MaterialTheme.typography.titleMedium)
        Text("이 폰에 저장된 ${petName}와(과)의 대화예요.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = {
                save.launch("watchout-chat-${LocalDate.now().format(DateTimeFormatter.BASIC_ISO_DATE)}.txt")
            }) { Text("내보내기") }
            OutlinedButton(onClick = { confirmClear = true }) { Text("지우기", color = MaterialTheme.colorScheme.error) }
        }
        done?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.primary) }
    }
    if (confirmClear) {
        AlertDialog(
            onDismissRequest = { confirmClear = false },
            title = { Text("채팅 기록을 지울까요?") },
            text = { Text("이 폰에 저장된 대화가 모두 지워져요. 먼저 내보내기를 권해요.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmClear = false
                    ChatHub.clear()
                    done = "채팅 기록을 지웠어요."
                }) { Text("지우기", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("취소") } },
        )
    }
}
