// 백업 내보내기·불러오기 버튼과 그 창들 (#110): 비밀번호 받기 → 파일 고르기 → 내용 확인 → 넣기.
// ⚙️ 설정 탭, 이름 정하기 화면, 튜토리얼 첫 화면이 같이 쓴다. 실제 일은 [SettingsViewModel]이 한다.

package com.watchout.mobile.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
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
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.backup.BackupCrypto
import com.watchout.mobile.backup.SettingsViewModel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.LocalDate
import java.time.format.DateTimeFormatter

// ── 버튼과 진행 표시 ──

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

    // ── 창: 비밀번호 → 내용 확인 → 결과 안내 ──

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

// ── 비밀번호 창 ──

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
                PasswordField(value = pw, onChange = { pw = it }, label = "비밀번호")
                if (confirm) PasswordField(value = pw2, onChange = { pw2 = it }, label = "한 번 더")
                if (error != null && pw.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = { TextButton(onClick = { onDone(pw.toCharArray()) }, enabled = error == null) { Text("확인") } },
        dismissButton = { TextButton(onClick = onCancel) { Text("취소") } },
    )
}

/** 글자를 ●로 가리는 비밀번호 한 칸. 오른쪽 눈 아이콘으로 보기/숨기기 (#191) */
@Composable
private fun PasswordField(value: String, onChange: (String) -> Unit, label: String) {
    var visible by remember { mutableStateOf(false) }
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        label = { Text(label) },
        singleLine = true,
        visualTransformation = PasswordVisibility.transformation(visible),
        trailingIcon = { PasswordVisibilityButton(visible) { visible = !visible } },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
    )
}
