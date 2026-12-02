package com.watchout.mobile.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.activity.result.PickVisualMediaRequest
import androidx.compose.material3.HorizontalDivider
import androidx.compose.foundation.clickable
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.backup.BackupCrypto
import com.watchout.mobile.backup.SettingsViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.LocalDate
import java.time.format.DateTimeFormatter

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

        SettingsRow(
            title = "⌚ 워치",
            status = when {
                !usesWatch -> "워치 없이 폰 채팅·음성으로 써요 (제스처 탭 숨김)"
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

        Column(Modifier.padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("⚠️ 계정 초기화", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.error)
            Text(
                "보호자 연락처, 응급 문자, 워치 제스처, 채팅 기록을 모두 지우고 처음 설정부터 다시 해요. " +
                    "로그인과 모드는 그대로예요. 되돌릴 수 없으니 먼저 백업을 권해요.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            OutlinedButton(onClick = { confirmReset = true }, modifier = Modifier.fillMaxWidth()) {
                Text("계정 초기화", color = MaterialTheme.colorScheme.error)
            }
        }
    }

    if (confirmReset) {
        ResetConfirmDialog(
            phrase = resetPhrase(user),
            what = "보호자 연락처, 응급 문자, 워치 제스처, 채팅 기록이 모두 지워져요.",
            onConfirm = {
                confirmReset = false
                vm.reset(onDone = onResetDone)
            },
            onCancel = { confirmReset = false },
        )
    }
}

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
        Column(Modifier.padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("⚠️ 계정 초기화", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.error)
            Text(
                "가족 연결을 끊고 채팅 기록을 지운 뒤, 처음 안내부터 다시 해요. 로그인과 모드는 그대로예요.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            OutlinedButton(onClick = { confirmReset = true }, modifier = Modifier.fillMaxWidth()) {
                Text("계정 초기화", color = MaterialTheme.colorScheme.error)
            }
        }
    }
    if (confirmReset) {
        ResetConfirmDialog(
            phrase = resetPhrase(user),
            what = "연결된 가족과의 연결이 끊기고 채팅 기록이 지워져요.",
            onConfirm = {
                confirmReset = false
                onReset()
            },
            onCancel = { confirmReset = false },
        )
    }
}

/**
 * 로봇카 정보를 바꾸는 방법. 보호자는 바꿀 수 없다([editable] false): 가족(환자)이 정한 것을 본다.
 */
class PetEditor(
    val name: String,
    val image: androidx.compose.ui.graphics.ImageBitmap?,
    val editable: Boolean,
    val onRename: (String) -> Unit = {},
    val onPhoto: (android.net.Uri) -> Boolean = { false },
    val onClearPhoto: () -> Unit = {},
)

/** 로봇카 정보: 프로필 사진과 이름. 누르면 바꾸는 창 (#113) */
@Composable
private fun PetInfoRow(pet: PetEditor) {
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
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) failed = !pet.onPhoto(uri)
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
                        onValueChange = { name = it.take(com.watchout.mobile.chat.PetProfile.MAX_NAME) },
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

/** 채팅 기록: 내보내기(글자 파일) · 지우기 (#113) */
@Composable
private fun ChatHistoryRows(petName: String) {
    val context = LocalContext.current
    var confirmClear by remember { mutableStateOf(false) }
    var done by remember { mutableStateOf<String?>(null) }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/plain")) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        done = runCatching {
            context.contentResolver.openOutputStream(uri, "wt")!!.use {
                it.write(com.watchout.mobile.chat.ChatHub.exportText(petName).toByteArray(Charsets.UTF_8))
            }
            "채팅 기록을 저장했어요."
        }.getOrElse { "저장하지 못했어요." }
    }
    Column(Modifier.fillMaxWidth().padding(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("💬 채팅 기록", style = MaterialTheme.typography.titleMedium)
        Text("이 폰에 저장된 ${petName}와(과)의 대화예요.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = {
                save.launch("watchout-chat-${java.time.LocalDate.now().format(java.time.format.DateTimeFormatter.BASIC_ISO_DATE)}.txt")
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
                    com.watchout.mobile.chat.ChatHub.clear(context)
                    done = "채팅 기록을 지웠어요."
                }) { Text("지우기", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("취소") } },
        )
    }
}

/** 설정 화면 틀: 왼쪽 위에 지금 모드, 아래로 구분선으로 나눈 항목들 */
@Composable
private fun SettingsColumn(modeLabel: String, content: @Composable () -> Unit) {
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

/** 계정: 이름(수정), 이메일, [모드 바꾸기] [로그아웃] */
@Composable
private fun AccountSection(user: AppUser, onEditName: (String) -> Unit, onChangeMode: () -> Unit, onSignOut: () -> Unit) {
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

/** 설정 한 줄: 제목 + 설명 (+ 오른쪽 스위치나 ›) */
@Composable
private fun SettingsRow(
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

/**
 * 백업 내보내기·불러오기 버튼과 그 대화상자들. 설정 탭과 튜토리얼 첫 화면에서 함께 쓴다.
 * @param allowExport false면 불러오기만 (튜토리얼: 새 폰이라 내보낼 것이 없다)
 */
@Composable
fun BackupButtons(vm: SettingsViewModel, allowExport: Boolean, onRestored: () -> Unit = {}) {
    val state by vm.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val resolver = context.contentResolver

    // 내보내기: 비밀번호 먼저 받고 → 저장할 곳 고르기 → 쓰기
    var askExportPassword by remember { mutableStateOf(false) }
    var exportPassword by remember { mutableStateOf<CharArray?>(null) }
    val createFile = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        val pw = exportPassword
        exportPassword = null
        if (uri == null || pw == null) {
            pw?.fill(' ')
            return@rememberLauncherForActivityResult
        }
        vm.export(pw) { text ->
            withContext(Dispatchers.IO) {
                val out = resolver.openOutputStream(uri, "wt") ?: error("파일을 열 수 없어요")
                out.use { it.write(text.toByteArray(Charsets.UTF_8)) }
            }
        }
    }

    // 불러오기: 파일 고르기 → 읽기 → 비밀번호 → 내용 확인 → 넣기
    var importText by remember { mutableStateOf<String?>(null) }
    val openFile = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        importText = runCatching {
            resolver.openInputStream(uri)?.use { it.readBytes().toString(Charsets.UTF_8) }
        }.getOrNull()
    }

    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.fillMaxWidth()) {
        if (allowExport) {
            Button(onClick = { askExportPassword = true }, enabled = state.busy == null, modifier = Modifier.weight(1f)) {
                Text("백업 내보내기")
            }
        }
        OutlinedButton(onClick = { openFile.launch(arrayOf("*/*")) }, enabled = state.busy == null, modifier = Modifier.weight(1f)) {
            Text("백업 불러오기")
        }
    }
    state.busy?.let {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            CircularProgressIndicator(Modifier.padding(4.dp))
            Text(it)
        }
    }

    if (askExportPassword) {
        PasswordDialog(
            title = "백업 비밀번호 정하기",
            note = "불러올 때 이 비밀번호가 필요해요. 잊으면 아무도 열 수 없어요.",
            confirm = true,
            onDone = { pw ->
                askExportPassword = false
                exportPassword = pw
                createFile.launch("watchout-backup-${LocalDate.now().format(DateTimeFormatter.BASIC_ISO_DATE)}.json")
            },
            onCancel = { askExportPassword = false },
        )
    }
    importText?.let { text ->
        PasswordDialog(
            title = "백업 비밀번호",
            note = "백업을 만들 때 정한 비밀번호를 넣어 주세요.",
            confirm = false,
            onDone = { pw ->
                importText = null
                vm.open(text, pw)
            },
            onCancel = { importText = null },
        )
    }
    state.opened?.let { data ->
        AlertDialog(
            onDismissRequest = vm::cancelOpened,
            title = { Text("이 백업을 불러올까요?") },
            text = {
                Text(
                    SettingsViewModel.summary(data) +
                        "\n\n응급 문자는 백업 내용으로 바뀌고, 보호자는 없는 번호만 더해요. 워치 제스처는 백업 것으로 바뀌어요.",
                )
            },
            confirmButton = { TextButton(onClick = { vm.restoreOpened(onRestored) }) { Text("불러오기") } },
            dismissButton = { TextButton(onClick = vm::cancelOpened) { Text("취소") } },
        )
    }
    state.message?.let { msg ->
        AlertDialog(
            onDismissRequest = vm::dismissMessage,
            text = { Text(msg) },
            confirmButton = { TextButton(onClick = vm::dismissMessage) { Text("확인") } },
        )
    }
}

/** 비밀번호 받기. [confirm]이면 두 번 넣어 맞는지 본다 (내보낼 때) */
@Composable
private fun PasswordDialog(title: String, note: String, confirm: Boolean, onDone: (CharArray) -> Unit, onCancel: () -> Unit) {
    var pw by remember { mutableStateOf("") }
    var pw2 by remember { mutableStateOf("") }
    val error = when {
        pw.length < BackupCrypto.MIN_PASSWORD -> "${BackupCrypto.MIN_PASSWORD}자 이상 넣어 주세요"
        confirm && pw != pw2 -> "두 비밀번호가 달라요"
        else -> null
    }
    AlertDialog(
        onDismissRequest = onCancel,
        title = { Text(title) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(note, style = MaterialTheme.typography.bodyMedium)
                OutlinedTextField(
                    value = pw,
                    onValueChange = { pw = it },
                    label = { Text("비밀번호") },
                    singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                )
                if (confirm) {
                    OutlinedTextField(
                        value = pw2,
                        onValueChange = { pw2 = it },
                        label = { Text("한 번 더") },
                        singleLine = true,
                        visualTransformation = PasswordVisualTransformation(),
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    )
                }
                if (error != null && pw.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = { TextButton(onClick = { onDone(pw.toCharArray()) }, enabled = error == null) { Text("확인") } },
        dismissButton = { TextButton(onClick = onCancel) { Text("취소") } },
    )
}

/** 따라 써야 하는 계정 초기화 문장 (이름이 들어 있어 누구 계정인지 다시 보게 한다) */
fun resetPhrase(user: AppUser) = "계정을 초기화합니다. (${user.shownName})"

/** 실수로 누르지 않게 긴 문장을 똑같이 적어야 지운다 (#113, 보호자 삭제·로봇카 끊기와 같은 안전장치) */
@Composable
private fun ResetConfirmDialog(phrase: String, what: String, onConfirm: () -> Unit, onCancel: () -> Unit) {
    var typed by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onCancel,
        title = { Text("정말 계정을 초기화할까요?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("$what 되돌릴 수 없어요.\n계속하려면 아래 문장을 똑같이 적어 주세요.")
                Text(phrase, style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.error)
                OutlinedTextField(value = typed, onValueChange = { typed = it }, label = { Text("여기에 똑같이 적기") })
            }
        },
        confirmButton = {
            TextButton(onClick = onConfirm, enabled = typed.trim().replace(Regex("\\s+"), " ") == phrase) {
                Text("초기화", color = MaterialTheme.colorScheme.error)
            }
        },
        dismissButton = { TextButton(onClick = onCancel) { Text("취소") } },
    )
}
