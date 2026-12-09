// 워치 첫 화면 세 가지: 사용자 첫 화면(로봇카·내 제스처·채팅 버튼 셋), 보호자 모드 안내 화면(#113),
// 개발자 모드 메뉴(음성 명령·낙상 데모·찬 손). 폰이 필요 없는 개발 도구(실시간 인식·데이터 모으기·
// 삼성 제스처 수집·빛 신호 테스트)는 따로 설치하는 "WatchOut 도구" 앱(src/tools)에 있다 (#180).
// 어떤 화면을 보여 줄지는 MenuScreen이 개발자 모드·폰 앱 모드를 보고 고른다.
package com.watchout.wear.ui

import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.CompactChip
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import com.watchout.gesture.WearingHand
import com.watchout.wear.HandPref
import com.watchout.wear.core.WatchState
import com.watchout.wear.core.PhoneLink
import com.watchout.wear.core.connectionSummary

/** 첫 화면 버튼 높이 (기본 52dp → 3개가 둥근 화면 안에 들어가게 줄임. 46dp는 아래 버튼이 잘렸다) */
private val HOME_CHIP_HEIGHT = 40.dp

// ── 메뉴 (화면 고르기) ──

@Composable
fun MenuScreen(
    sensorsAvailable: Boolean,
    onCar: () -> Unit,
    onGestures: () -> Unit,
    onVoice: () -> Unit,
    onChat: () -> Unit,
    onFall: () -> Unit,
    gestureCount: Int,
    devMode: Boolean,
    onTitleTap: () -> String?,
    onExitDevMode: () -> Unit,
) {
    val context = LocalContext.current
    val titleTap: () -> Unit = { onTitleTap()?.let { Toast.makeText(context, it, Toast.LENGTH_SHORT).show() } }

    // 사용자 화면은 버튼이 세 개뿐이라 스크롤 없이 한 화면에 고정한다
    // 짝인 폰이 보호자 모드면 감지·제스처 없이 안내만 (#113)
    if (!devMode && WatchState.role == PhoneLink.ROLE_GUARDIAN) {
        GuardianWatchScreen(onTitleTap = titleTap)
        return
    }
    if (!devMode) {
        HomeScreen(
            gestureCount = gestureCount,
            sensorsAvailable = sensorsAvailable,
            onCar = onCar,
            onGestures = onGestures,
            onChat = onChat,
            onTitleTap = titleTap,
        )
        return
    }

    DevMenu(
        sensorsAvailable = sensorsAvailable,
        gestureCount = gestureCount,
        onTitleTap = titleTap,
        onCar = onCar,
        onGestures = onGestures,
        onVoice = onVoice,
        onFall = onFall,
        onExitDevMode = onExitDevMode,
    )
}

// ── 사용자 첫 화면 ──

/**
 * 사용자 첫 화면: 스크롤 없이 한 화면에 로봇카 · 내 제스처 · 채팅 세 버튼만 보여준다.
 * 낙상 감지는 로봇카에 연결되면 뒤에서 돌고, 감지되면 팝업만 뜬다.
 *
 * 둥근 화면에 딱 맞추려고
 * - 시계(TimeText)는 이 화면에서만 빼서 제목과 겹치지 않게 하고 (제목은 개발자 모드 7번 누르기에 쓴다)
 * - 버튼 설명(두 번째 줄)을 없애 버튼 높이를 줄이고 ([HOME_CHIP_HEIGHT])
 * - 위·아래 버튼은 가운데보다 좁게 해서 둥근 가장자리에 잘리지 않게 한다 (아래가 가장 좁다).
 * 로봇카 연결 여부는 버튼 글자 끝의 ✓로 보여준다.
 */
@Composable
private fun HomeScreen(
    gestureCount: Int,
    sensorsAvailable: Boolean,
    onCar: () -> Unit,
    onGestures: () -> Unit,
    onChat: () -> Unit,
    onTitleTap: () -> Unit,
) {
    val connected = WatchState.connection == WatchState.Connection.CONNECTED
    Scaffold {
        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.spacedBy(4.dp, Alignment.CenterVertically),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            DevTitle(onTitleTap = onTitleTap, small = true)
            HomeChip("🚗 로봇카" + if (connected) " ✓" else "", widthFraction = 0.80f, onClick = onCar)
            HomeChip(
                "✋ 내 제스처" + if (gestureCount > 0) " ($gestureCount)" else "",
                widthFraction = 0.88f,
                onClick = onGestures,
                enabled = sensorsAvailable,
            )
            // 이 워치에는 기기 안 음성 인식이 없어 음성 명령 대신 채팅(키보드 음성 입력)을 둔다 (#113). 음성 명령은 개발자 메뉴에
            HomeChip("💬 채팅", widthFraction = 0.72f, onClick = onChat)
        }
    }
}

/** 첫 화면 버튼: 한 줄짜리, 높이를 줄인 버튼 */
@Composable
private fun HomeChip(label: String, widthFraction: Float, onClick: () -> Unit, enabled: Boolean = true) {
    Chip(
        modifier = Modifier.fillMaxWidth(widthFraction).height(HOME_CHIP_HEIGHT),
        label = { Text(label, maxLines = 1) },
        onClick = onClick,
        enabled = enabled,
    )
}

// ── 보호자 모드 첫 화면 ──

/**
 * 짝인 폰이 **보호자 모드**일 때의 워치 첫 화면 (#113).
 * 보호자 워치는 넘어짐 감지·제스처를 하지 않는다. 가족 응급 알림은 폰 푸시 알림이 워치로 그대로 온다.
 */
@Composable
fun GuardianWatchScreen(onTitleTap: () -> Unit) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 28.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        DevTitle(onTitleTap = onTitleTap, small = true)
        Text("👪 보호자 모드", style = MaterialTheme.typography.title3)
        Text(
            "가족이 넘어지면 폰 알림이\n이 워치로 와요.\n\n넘어짐 감지·제스처는\n본인(환자) 워치에서만 해요.",
            style = MaterialTheme.typography.caption2,
            textAlign = TextAlign.Center,
            color = Color.LightGray,
            modifier = Modifier.padding(top = 6.dp),
        )
    }
}

// ── 개발자 모드 메뉴 ──

/**
 * 개발자 모드 메뉴: 사용자 화면 버튼 + 폰이 필요한 개발 도구 버튼을 한 목록에.
 * 폰 없이 되는 도구는 "WatchOut 도구" 앱에 있다 (#180).
 */
@Composable
private fun DevMenu(
    sensorsAvailable: Boolean,
    gestureCount: Int,
    onTitleTap: () -> Unit,
    onCar: () -> Unit,
    onGestures: () -> Unit,
    onVoice: () -> Unit,
    onFall: () -> Unit,
    onExitDevMode: () -> Unit,
) {
    val context = LocalContext.current
    // 찬 손: 감지(DetectionPipeline)·워치 제스처 등록(GestureCapture)이 읽는다. 도구 앱의 찬 손 설정과는 따로다
    var hand by remember { mutableStateOf(HandPref.get(context)) }
    ListScreen {
        item { DevTitle(onTitleTap = onTitleTap) }
        if (!sensorsAvailable) {
            item { Text("⚠ 가속도·자이로 센서가 없어요", color = WarnPink, textAlign = TextAlign.Center) }
        }
        // ── 사용자 화면: 로봇카, 내 제스처, 음성 명령 (낙상 감지는 연결되면 뒤에서 돌고, 감지되면 팝업만 뜬다) ──
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("🚗 로봇카 연결") },
                secondaryLabel = { Text(WatchState.connectionSummary()) },
                onClick = onCar,
            )
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("✋ 내 제스처") },
                secondaryLabel = { Text("${gestureCount}개 등록됨") },
                onClick = onGestures,
                enabled = sensorsAvailable,
            )
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("🎤 음성 명령") },
                secondaryLabel = { Text("누른 채로 \"이리 와\"") },
                onClick = onVoice,
            )
        }
        // ----- 개발자 모드 -----
        item { Text("개발자 모드", style = MaterialTheme.typography.caption2, color = Color.Gray) }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("🆘 낙상 감지 데모") },
                secondaryLabel = { Text("켜고 끄기 · 낙상 테스트") },
                onClick = onFall,
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
        item {
            Chip(
                modifier = Modifier.fillMaxWidth(),
                label = { Text("착용: ${if (hand == WearingHand.LEFT) "왼손" else "오른손"}") },
                secondaryLabel = { Text("눌러서 바꾸기") },
                onClick = {
                    hand = if (hand == WearingHand.LEFT) WearingHand.RIGHT else WearingHand.LEFT
                    HandPref.set(context, hand)
                },
                colors = ChipDefaults.secondaryChipColors(),
            )
        }
        item { CompactChip(onClick = onExitDevMode, label = { Text("개발자 모드 끄기") }) }
    }
}
