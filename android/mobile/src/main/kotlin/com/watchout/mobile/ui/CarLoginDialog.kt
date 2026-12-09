// 🔒 로봇카 MQTT 아이디·비밀번호 팝업 (#189, 차 쪽 #135).
package com.watchout.mobile.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.watchout.mobile.car.CarUiState
import com.watchout.mobile.car.CarViewModel
import com.watchout.mobile.car.LoginPrompt

/**
 * 로봇카가 아이디·비밀번호 때문에 접속을 거절하면 뜨는 팝업 (#189).
 * 지금 차에는 비밀번호가 없어서 뜨지 않는다. 차에 비밀번호를 걸면(#135) 그때 뜬다.
 *
 * [연결]을 누르면 이 로봇카(차 id)에 저장하고 바로 다시 연결한다. 비밀번호는 미리 채우지 않는다.
 * [나중에]로 닫으면 연결 상자의 [다시 시도]를 눌러 차가 또 거절할 때 다시 뜬다.
 */
@Composable
fun CarLoginDialogHost(state: CarUiState, vm: CarViewModel) {
    if (!state.showLogin) return
    val prompt = state.link.loginPrompt ?: return
    // 차가 바뀌면 입력을 새로 시작한다. 아이디는 저장한 것으로 채운다
    val carKey = state.link.car?.key
    var user by remember(carKey) { mutableStateOf(vm.savedLoginUser()) }
    var password by remember(carKey) { mutableStateOf("") }
    var visible by remember(carKey) { mutableStateOf(false) } // 눈 아이콘으로 보기/숨기기 (#191과 같게)

    AlertDialog(
        onDismissRequest = vm::dismissLogin,
        title = { Text("🔒 로봇카 비밀번호") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    when (prompt) {
                        LoginPrompt.REQUIRED -> "${state.link.car?.name ?: "로봇카"}에 비밀번호가 걸려 있어요. " +
                            "로봇카를 설정한 사람에게 아이디와 비밀번호를 받아 입력해 주세요."
                        LoginPrompt.WRONG -> "저장한 아이디·비밀번호가 맞지 않아요. 다시 입력해 주세요."
                    },
                )
                OutlinedTextField(
                    value = user,
                    onValueChange = { user = it },
                    label = { Text("아이디") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii, imeAction = ImeAction.Next),
                )
                OutlinedTextField(
                    value = password,
                    onValueChange = { password = it },
                    label = { Text("비밀번호") },
                    singleLine = true,
                    visualTransformation = PasswordVisibility.transformation(visible),
                    trailingIcon = { PasswordVisibilityButton(visible) { visible = !visible } },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Done),
                )
                state.loginError?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                Text(
                    "이 폰에만 저장돼요. 앱 백업 파일에는 들어가지 않아요.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        },
        confirmButton = {
            TextButton(onClick = { if (vm.submitLogin(user, password)) password = "" }) { Text("연결") }
        },
        dismissButton = { TextButton(onClick = vm::dismissLogin) { Text("나중에") } },
    )
}
