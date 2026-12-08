// 폰 앱의 유일한 Activity. 로그인 여부를 보고 로그인 화면 또는 [SignedInApp]을 그린다.
// 모든 화면 위에 빛 신호 화면(PhoneBeaconOverlay, #148)을 겹쳐 그린다.

package com.watchout.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.watchout.mobile.auth.LoginViewModel
import com.watchout.mobile.ui.LoginScreen
import com.watchout.mobile.ui.PhoneBeaconOverlay

/**
 * 폰 앱의 유일한 화면(Activity). 로그인 상태를 보고 어떤 화면을 그릴지 정한다.
 *
 *   로그아웃 상태 → LoginScreen
 *   로그인        → [SignedInApp]: 이름 정하기 → 모드 고르기 → [PatientMode](본인) / [GuardianMode](보호자)
 *
 * 로그인·로그아웃하면 currentUser가 바뀌고, 화면이 자동으로 바뀐다.
 */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val container = (application as WatchOutApp).container

        setContent {
            MaterialTheme {
                // 앱 화면 위에 빛 신호 화면을 겹쳐 그리려고 Box로 감싼다 (#148)
                Box(Modifier.fillMaxSize()) {
                    val user by container.authRepository.currentUser.collectAsStateWithLifecycle()
                    val current = user

                    // 로그아웃할 때마다 1씩 늘어나는 번호. 화면을 돌려도(rememberSaveable) 유지된다.
                    // ViewModel 이름표(key)에 넣어서, 다시 로그인하면 항상 새 ViewModel을 만든다.
                    // (같은 계정이라도 로그아웃 때 끊긴 Firestore 실시간 연결을 다시 쓰지 않게)
                    var signOutCount by rememberSaveable { mutableIntStateOf(0) }
                    LaunchedEffect(current == null) {
                        if (current == null) signOutCount++
                    }

                    if (current == null) {
                        val vm: LoginViewModel = viewModel(factory = LoginViewModel.factory(container.authRepository))
                        LoginScreen(
                            vm = vm,
                            onGoogleClick = {
                                vm.signInWithGoogle { container.googleSignIn.requestIdToken(this@MainActivity) }
                            },
                        )
                    } else {
                        SignedInApp(container, this@MainActivity, current, sessionKey = "${current.uid}#$signOutCount")
                    }
                    // 가장 나중에 그려서 어느 화면 위에서든 맨 위에 보인다. 깜빡일 때만 나타난다 (#148)
                    PhoneBeaconOverlay()
                }
            }
        }
    }
}
