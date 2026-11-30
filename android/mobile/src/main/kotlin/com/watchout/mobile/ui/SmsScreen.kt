package com.watchout.mobile.ui

import android.Manifest
import android.content.pm.PackageManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.watchout.mobile.auth.AppUser
import com.watchout.mobile.sms.SmsTemplate
import com.watchout.mobile.sms.SmsViewModel

/**
 * 응급 문자 설정 화면 (본인 모드).
 * 문자에 들어갈 이름·주소·참고를 고치고, 실제로 갈 문자를 미리 본다. 폰 안에만 저장한다.
 * 로봇카가 쓰러짐을 확정하면 **이 폰이** 👪 보호자 탭의 번호로 이 문자를 보낸다 (#78).
 * 앱 화면이 닫혀 있어도 보내야 하므로, 문자 권한을 미리 받아 둔다.
 */
@Composable
fun SmsScreen(vm: SmsViewModel, user: AppUser, onChangeMode: () -> Unit, onSignOut: () -> Unit) {
    val state by vm.state.collectAsStateWithLifecycle()
    val s = state.settings

    Column(
        modifier = Modifier
            .fillMaxSize()
            .safeDrawingPadding()
            .imePadding()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        ModeHeader(title = "응급 문자", user = user, onChangeMode = onChangeMode, onSignOut = onSignOut)
        Text(
            "로봇카가 쓰러짐을 확인하면 이 폰이 👪 보호자 탭에 등록한 번호로 이 문자를 보내요.",
            style = MaterialTheme.typography.bodyMedium,
        )
        SmsPermissionCard()

        OutlinedTextField(
            value = s.name,
            onValueChange = vm::onName,
            label = { Text("이름") },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = s.address,
            onValueChange = vm::onAddress,
            label = { Text("주소 (구조하러 올 곳)") },
            supportingText = { Text("${s.address.length}/${SmsTemplate.MAX_ADDRESS}") },
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = s.note,
            onValueChange = vm::onNote,
            label = { Text("참고 (복용 약, 지병 등 · 선택)") },
            supportingText = { Text("${s.note.length}/${SmsTemplate.MAX_NOTE}") },
            modifier = Modifier.fillMaxWidth(),
        )

        Button(onClick = vm::save, enabled = state.dirty, modifier = Modifier.fillMaxWidth()) {
            Text(if (state.saved && !state.dirty) "저장했어요" else "저장")
        }

        Text("미리보기", style = MaterialTheme.typography.titleMedium)
        Card(Modifier.fillMaxWidth()) {
            Text(state.preview, style = MaterialTheme.typography.bodyMedium, modifier = Modifier.padding(16.dp))
        }
        Text(
            "※ 119에는 실제로 보내지 않아요 (데모는 시뮬레이션).",
            style = MaterialTheme.typography.bodySmall,
        )
    }
}

/** 문자 권한이 없으면 [허용] 버튼을 보여준다. 응급 때는 화면을 볼 수 없으니 미리 받아 둔다 */
@Composable
private fun SmsPermissionCard() {
    val context = LocalContext.current
    fun granted() = ContextCompat.checkSelfPermission(context, Manifest.permission.SEND_SMS) ==
        PackageManager.PERMISSION_GRANTED
    var ok by remember { mutableStateOf(granted()) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { ok = it }

    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (ok) {
                Text("✅ 문자 권한 있음 — 응급 때 자동으로 보낼 수 있어요")
            } else {
                Text("문자 권한이 없어요. 허용하지 않으면 응급 때 문자가 가지 않아요.", color = MaterialTheme.colorScheme.error)
                OutlinedButton(onClick = { launcher.launch(Manifest.permission.SEND_SMS) }, modifier = Modifier.fillMaxWidth()) {
                    Text("문자 권한 허용")
                }
            }
        }
    }
}
