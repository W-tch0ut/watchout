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
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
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
 * ⚙️ 설정 탭 (#110): 백업 내보내기·불러오기, 튜토리얼 다시 보기, 계정 초기화, 모드 바꾸기·로그아웃.
 */
@Composable
fun SettingsScreen(
    vm: SettingsViewModel,
    user: AppUser,
    onChangeMode: () -> Unit,
    onSignOut: () -> Unit,
    onReplayTutorial: () -> Unit,
    onResetDone: () -> Unit,
) {
    var confirmReset by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ModeHeader(title = "설정", user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)

        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("💾 백업", style = MaterialTheme.typography.titleMedium)
                Text(
                    "내 제스처(워치), 보호자 연락처, 응급 문자 내용을 파일 하나로 저장해요. " +
                        "폰이나 워치를 바꿨을 때 불러오면 그대로 돌아와요.\n" +
                        "전화번호·주소 같은 민감한 정보가 들어 있어서 비밀번호로 잠가요.",
                    style = MaterialTheme.typography.bodyMedium,
                )
                BackupButtons(vm, allowExport = true)
            }
        }

        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("📖 튜토리얼", style = MaterialTheme.typography.titleMedium)
                Text("처음 설정 안내를 다시 볼 수 있어요.", style = MaterialTheme.typography.bodyMedium)
                OutlinedButton(onClick = onReplayTutorial, modifier = Modifier.fillMaxWidth()) { Text("튜토리얼 다시 보기") }
            }
        }

        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("⚠️ 계정 초기화", style = MaterialTheme.typography.titleMedium)
                Text(
                    "보호자 연락처, 응급 문자 내용, 워치 제스처를 모두 지우고 처음 설정부터 다시 해요. " +
                        "로그인과 모드(본인/보호자)는 그대로예요. 되돌릴 수 없으니 먼저 백업을 권해요.",
                    style = MaterialTheme.typography.bodyMedium,
                )
                Button(
                    onClick = { confirmReset = true },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error),
                    modifier = Modifier.fillMaxWidth(),
                ) { Text("계정 초기화") }
            }
        }
    }

    if (confirmReset) {
        ResetConfirmDialog(
            onConfirm = {
                confirmReset = false
                vm.reset(onDone = onResetDone)
            },
            onCancel = { confirmReset = false },
        )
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

/** 실수로 누르지 않게 "초기화"를 직접 적어야 지운다 */
@Composable
private fun ResetConfirmDialog(onConfirm: () -> Unit, onCancel: () -> Unit) {
    var typed by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onCancel,
        title = { Text("정말 초기화할까요?") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("보호자 연락처, 응급 문자, 워치 제스처가 모두 지워져요. 되돌릴 수 없어요.\n계속하려면 아래에 '초기화'라고 적어 주세요.")
                OutlinedTextField(value = typed, onValueChange = { typed = it }, singleLine = true, label = { Text("초기화") })
            }
        },
        confirmButton = {
            TextButton(onClick = onConfirm, enabled = typed.trim() == RESET_WORD) {
                Text("지우기", color = MaterialTheme.colorScheme.error)
            }
        },
        dismissButton = { TextButton(onClick = onCancel) { Text("취소") } },
    )
}

private const val RESET_WORD = "초기화"
