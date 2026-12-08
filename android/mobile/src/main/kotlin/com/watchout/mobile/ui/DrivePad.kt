// 🕹 로봇카 조종 (#205): 목록 안의 작은 칸(DrivePad: 조종 시작 버튼·안내)과,
// 조종 중에만 화면 위에 겹쳐 뜨는 반투명 조종 층(DriveOverlay: 떠 있는 조이스틱 + 돌기 버튼 2개 + 조종 끝 + 장애물 알림).
// 모바일 게임처럼 화면 내용은 그대로 보이고, 그 위 왼쪽 아래에 반투명 조이스틱이 고정돼 있다.
// 규칙(잠금·속도·막힘)은 CarViewModel/DriveControl이 정하고, 여기는 손가락 위치를 알려 주고 그리기만 한다.
package com.watchout.mobile.ui

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.Spring
import androidx.compose.animation.core.spring
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.waitForUpOrCancellation
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.watchout.mobile.car.DriveInput
import com.watchout.mobile.car.DriveUiState
import com.watchout.mobile.car.DriveUnlock
import kotlinx.coroutines.launch
import kotlin.math.max
import kotlin.math.sqrt

/**
 * 🕹 목록 안의 조종 칸 (#205). 잠겨 있을 때는 [🎮 조종 시작] 버튼과 안내만 있다.
 * 열리면(조종 시작, 또는 낙상 확인 뒤) 화면 위에 [DriveOverlay]가 겹쳐 뜨고, 여기는 "조종 중" 한 줄만 남는다.
 *
 * @param connected 로봇카에 연결됐나 (아니면 시작 버튼도 흐리게)
 */
@Composable
fun DrivePad(drive: DriveUiState, connected: Boolean, onStart: () -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("🕹 조종", style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            if (!drive.unlocked) {
                Button(onClick = onStart, enabled = connected) { Text("🎮 조종 시작") }
            }
        }
        val hint = when {
            !connected -> "로봇카에 연결되면 조종할 수 있어요"
            drive.unlocked -> "🎮 조종 중이에요. 왼쪽 아래 조이스틱을 눌러서 끌어요"
            drive.message != null -> drive.message
            drive.unlock == DriveUnlock.LOCKED -> "🔒 실수로 움직이지 않게 잠겨 있어요. 🎮 조종 시작을 누르면 화면에 조이스틱이 나와요"
            else -> null
        }
        hint?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
    }
}

/**
 * 🕹 조종 중에만 화면 위에 겹쳐 뜨는 반투명 조종 층 (#205, 모바일 게임처럼).
 *
 * - 밑의 화면(버튼·기록)은 그대로 비쳐 보이지만, 조종하는 동안은 눌리지 않는다(실수로 다른 명령이 가지 않게).
 *   아래의 큰 ✋ 멈춰 버튼은 이 층 밖에 있어 늘 누를 수 있다.
 * - 왼쪽 아래에 **고정된** 반투명 조이스틱(위아래 앞뒤, 좌우 옆걸음). 움직일 영역이 넓지 않아 떠 있는 대신 한 자리에 둔다.
 * - 오른쪽 아래에 나란히(왼쪽·오른쪽) 더 투명하고 작은 돌기 버튼 2개(누르는 동안 제자리 돌기), 오른쪽 위 🔒 조종 끝.
 * - 장애물에 막히면 위쪽에 빨간 알림 + 짧은 진동, 조이스틱 위쪽 둘레가 빨개진다. 앞으로는 안 가고 뒤·옆·돌기는 된다.
 * - 나타날 때 조이스틱과 돌기 버튼이 작게 시작해 통통 튀며 커진다("띠용").
 * - 손가락이 닿아 있는 동안만 움직이고, 떼면 멈춘다 ([onInput]에 0을 알린다 → 로봇카에 멈춤).
 *   앱을 내리거나 이 층이 사라져도 손을 뗀 것으로 본다.
 *
 * @param onInput 손가락 입력이 바뀔 때마다 (조이스틱 x·y, 돌기 버튼)
 */
@Composable
fun DriveOverlay(drive: DriveUiState, onEnd: () -> Unit, onInput: (DriveInput) -> Unit, modifier: Modifier = Modifier) {
    // 조이스틱과 돌기 버튼을 같이 누를 수 있다 → 둘을 합쳐 하나의 입력으로 알린다
    var stick by remember { mutableStateOf(Offset.Zero) }
    var rotate by remember { mutableIntStateOf(0) }
    val report by rememberUpdatedState(onInput)
    fun send() = report(DriveInput(stick.x, stick.y, rotate))

    ReleaseWhenHidden {
        stick = Offset.Zero
        rotate = 0
        send()
    }
    val haptics = LocalHapticFeedback.current
    LaunchedEffect(drive.blocked) {
        if (drive.blocked) haptics.performHapticFeedback(HapticFeedbackType.LongPress)
    }
    // 나타날 때 "띠용": 작게 시작해 살짝 넘치게 커졌다가 제자리 (통통 튀는 스프링)
    val appear = remember { Animatable(APPEAR_FROM) }
    LaunchedEffect(Unit) {
        appear.animateTo(1f, spring(dampingRatio = Spring.DampingRatioMediumBouncy, stiffness = Spring.StiffnessLow))
    }

    // 형제끼리는 위에 그린 것(나중 것)이 손가락을 먼저 받는다:
    // 조이스틱 판(화면 전체를 덮어 밑의 버튼이 안 눌리게)이 맨 아래, 그 위에 돌기 버튼·조종 끝
    Box(modifier) {
        FixedJoystick(
            forwardBlocked = drive.blocked,
            knob = stick,
            appear = appear.value,
            onMove = {
                stick = it
                send()
            },
            modifier = Modifier.fillMaxSize(),
        )
        Column(
            horizontalAlignment = Alignment.End,
            verticalArrangement = Arrangement.spacedBy(8.dp),
            modifier = Modifier.align(Alignment.TopEnd).padding(8.dp),
        ) {
            Button(
                onClick = onEnd,
                colors = ButtonDefaults.buttonColors(
                    // 밑의 버튼과 겹쳐도 글자가 읽히게 다른 반투명보다 진하게
                    containerColor = MaterialTheme.colorScheme.inverseSurface.copy(alpha = END_BUTTON_ALPHA),
                    contentColor = MaterialTheme.colorScheme.inverseOnSurface,
                ),
            ) { Text("🔒 조종 끝") }
        }
        if (drive.blocked) {
            BlockedBanner(Modifier.align(Alignment.TopCenter).padding(top = 64.dp, start = 8.dp, end = 8.dp))
        }
        // 돌기 버튼은 오른쪽 아래에 나란히: 왼쪽 돌기는 왼쪽, 오른쪽 돌기는 오른쪽 (손가락 방향과 같게)
        Row(
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.Bottom,
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(end = 12.dp, bottom = 16.dp)
                .graphicsLayer {
                    scaleX = appear.value
                    scaleY = appear.value
                },
        ) {
            RotateButton(left = true, pressed = rotate == 1) { down ->
                rotate = if (down) 1 else if (rotate == 1) 0 else rotate
                send()
            }
            RotateButton(left = false, pressed = rotate == -1) { down ->
                rotate = if (down) -1 else if (rotate == -1) 0 else rotate
                send()
            }
        }
    }
}

/** 장애물에 막혔다는 빨간 알림 */
@Composable
private fun BlockedBanner(modifier: Modifier = Modifier) {
    Card(
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.errorContainer, // 막힘은 잘 보여야 해서 투명하지 않게
            contentColor = MaterialTheme.colorScheme.onErrorContainer,
        ),
        modifier = modifier.fillMaxWidth(),
    ) {
        Text(
            "🚧 앞에 장애물이 있어 앞으로 못 가요\n뒤로·옆으로 비키거나 돌아서 가 주세요",
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
        )
    }
}

/**
 * 왼쪽 아래에 **고정된** 반투명 조이스틱. 조이스틱 둘레(조금 넉넉하게 [GRAB_SLACK]배) 안을 누르고 끌면
 * 손잡이가 따라간다. 손가락 위치를 -1~1로 알려 준다 (x 오른쪽 +, y 위 +). 떼면 (0, 0).
 * 조이스틱 밖을 누르면 아무 일도 없다 (밑의 화면도 눌리지 않는다: 이 판이 덮고 있어서).
 * 손가락을 바깥으로 끌어도 둘레에서 멈춘다(최대 1).
 * 목록(LazyColumn) 위에 있어도 끄는 동안 목록이 스크롤되지 않게 손가락 움직임을 여기서 다 쓴다(consume).
 *
 * @param appear 나타날 때 튀어나오는 크기
 */
@Composable
private fun FixedJoystick(
    forwardBlocked: Boolean,
    knob: Offset,
    appear: Float,
    onMove: (Offset) -> Unit,
    modifier: Modifier = Modifier,
) {
    val move by rememberUpdatedState(onMove)
    val scope = rememberCoroutineScope()
    val haptics = LocalHapticFeedback.current
    // 손가락이 조이스틱을 잡고 있나 (잡는 동안 더 진하게)
    var touching by remember { mutableStateOf(false) }
    // 잡을 때 살짝 눌렸다 튀어 오르는 크기
    val pop = remember { Animatable(1f) }

    val base = MaterialTheme.colorScheme.surfaceVariant
    val ring = MaterialTheme.colorScheme.outline
    val knobColor = MaterialTheme.colorScheme.primary
    val blockedColor = MaterialTheme.colorScheme.error

    Box(
        modifier = modifier
            .semantics { contentDescription = "조이스틱: 왼쪽 아래 동그라미를 누르고 끌어요. 위로 밀면 앞으로, 아래로 뒤로, 옆으로 밀면 옆걸음" }
            .pointerInput(Unit) {
                val radius = STICK_RADIUS.toPx()
                fun toStick(p: Offset, o: Offset): Offset {
                    val r = radius * KNOB_TRAVEL
                    var dx = (p.x - o.x) / r
                    var dy = (p.y - o.y) / r
                    val len = sqrt(dx * dx + dy * dy)
                    if (len > 1f) {
                        dx /= len
                        dy /= len
                    }
                    return Offset(dx, -dy) // 화면 아래가 +y라서 뒤집는다 (위 = 앞)
                }
                awaitEachGesture {
                    val down = awaitFirstDown(requireUnconsumed = false)
                    val o = stickCenter(size.width.toFloat(), size.height.toFloat())
                    // 조이스틱 밖을 눌렀으면 무시 (손을 뗄 때까지 기다렸다 다음 손가락을 본다)
                    if ((down.position - o).getDistance() > radius * GRAB_SLACK) return@awaitEachGesture
                    down.consume()
                    touching = true
                    haptics.performHapticFeedback(HapticFeedbackType.TextHandleMove)
                    scope.launch {
                        pop.snapTo(POP_FROM)
                        pop.animateTo(1f, spring(dampingRatio = Spring.DampingRatioMediumBouncy, stiffness = Spring.StiffnessMedium))
                    }
                    move(toStick(down.position, o))
                    while (true) {
                        val event = awaitPointerEvent()
                        val change = event.changes.firstOrNull { it.id == down.id } ?: break
                        if (!change.pressed) break
                        change.consume()
                        move(toStick(change.position, o))
                    }
                    touching = false
                    move(Offset.Zero) // 뗐다 → 멈춤
                }
            },
    ) {
        Canvas(Modifier.fillMaxSize()) {
            val c = stickCenter(size.width, size.height)
            val r = STICK_RADIUS.toPx() * appear * (if (touching) pop.value else 1f)
            val alpha = if (touching) TOUCH_ALPHA else RESTING_ALPHA
            drawCircle(base, r, c, alpha = alpha)
            drawCircle(ring, r, c, alpha = alpha, style = Stroke(2.dp.toPx()))
            // 앞이 막혔으면 위쪽 둘레를 빨갛게 (막힘은 잘 보여야 해서 진하게)
            if (forwardBlocked) {
                drawArc(
                    blockedColor, startAngle = 225f, sweepAngle = 90f, useCenter = false,
                    topLeft = Offset(c.x - r, c.y - r), size = Size(r * 2, r * 2),
                    style = Stroke(8.dp.toPx(), cap = StrokeCap.Round),
                )
            }
            // 방향 표시 (작은 삼각형 4개)
            val tip = r * 0.82f
            val half = r * 0.09f
            val markColor = ring.copy(alpha = alpha)
            listOf(Offset(0f, -1f), Offset(0f, 1f), Offset(-1f, 0f), Offset(1f, 0f)).forEach { d ->
                val color = if (forwardBlocked && d.y < 0) blockedColor else markColor
                drawTriangle(c + d * tip, d, half, color)
            }
            // 손잡이 (안 잡으면 가운데)
            val travel = r * KNOB_TRAVEL
            val knobCenter = if (touching) Offset(c.x + knob.x * travel, c.y - knob.y * travel) else c
            drawCircle(knobColor, r * 0.32f, knobCenter, alpha = if (touching) KNOB_ALPHA else RESTING_ALPHA)
        }
    }
}

/** 고정 조이스틱의 가운데: 왼쪽 아래 (오른쪽 아래는 돌기 버튼). 누르는 판정과 그림이 같은 자리를 쓴다 */
private fun Density.stickCenter(width: Float, height: Float): Offset {
    val radius = STICK_RADIUS.toPx()
    return Offset(
        max(radius + 24.dp.toPx(), width * 0.25f),
        max(radius, height - radius - 24.dp.toPx()),
    )
}

private fun DrawScope.drawTriangle(tip: Offset, dir: Offset, half: Float, color: Color) {
    val back = tip - dir * (half * 1.6f)
    val side = Offset(-dir.y, dir.x) * half
    val path = Path().apply {
        moveTo(tip.x, tip.y)
        lineTo(back.x + side.x, back.y + side.y)
        lineTo(back.x - side.x, back.y - side.y)
        close()
    }
    drawPath(path, color)
}

/**
 * 누르고 있는 동안 도는 반투명 버튼. [left]: 왼쪽(시계 반대)으로 돌기.
 * 그림은 글자(↺ ↻) 대신 직접 그린다: 아래에서 **위로 올라가다 옆으로 꺾이는** 화살표 (#205, 사용자 요청).
 * 글꼴마다 ↺ ↻ 모양이 달라 화살표가 아래로 도는 것처럼 보였다.
 */
@Composable
private fun RotateButton(left: Boolean, pressed: Boolean, onPress: (Boolean) -> Unit) {
    val press by rememberUpdatedState(onPress)
    val bg = if (pressed) {
        MaterialTheme.colorScheme.primary.copy(alpha = 0.85f)
    } else {
        MaterialTheme.colorScheme.inverseSurface.copy(alpha = ROTATE_ALPHA)
    }
    val fg = if (pressed) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.inverseOnSurface
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            contentAlignment = Alignment.Center,
            modifier = Modifier
                .size(ROTATE_SIZE)
                .clip(RoundedCornerShape(20.dp))
                .background(bg)
                .semantics { contentDescription = if (left) "왼쪽으로 돌기 (누르고 있기)" else "오른쪽으로 돌기 (누르고 있기)" }
                .pointerInput(Unit) {
                    awaitEachGesture {
                        val down = awaitFirstDown(requireUnconsumed = false)
                        down.consume()
                        press(true)
                        waitForUpOrCancellation()?.consume()
                        press(false)
                    }
                },
        ) {
            Canvas(Modifier.fillMaxSize().padding(11.dp)) { drawTurnArrow(left, fg) }
        }
        Text(
            if (left) "왼쪽 돌기" else "오른쪽 돌기",
            style = MaterialTheme.typography.labelSmall,
            textAlign = TextAlign.Center,
            color = MaterialTheme.colorScheme.inverseOnSurface,
            modifier = Modifier
                .padding(top = 2.dp)
                .clip(RoundedCornerShape(8.dp))
                .background(MaterialTheme.colorScheme.inverseSurface.copy(alpha = ROTATE_ALPHA))
                .padding(horizontal = 6.dp, vertical = 1.dp),
        )
    }
}

/**
 * 위로 올라가다 옆으로 꺾이는 화살표 (도로 표지판의 좌회전·우회전처럼).
 * 왼쪽: 아래 가운데에서 위로 → 왼쪽으로 둥글게 꺾여 화살촉이 왼쪽. 오른쪽은 거울 모양.
 */
private fun DrawScope.drawTurnArrow(left: Boolean, color: Color) {
    val w = size.width
    val h = size.height
    fun x(f: Float) = if (left) w * f else w * (1f - f)
    val stroke = Stroke(width = w * 0.12f, cap = StrokeCap.Round, join = StrokeJoin.Round)
    val body = Path().apply {
        moveTo(x(0.66f), h * 0.92f)
        lineTo(x(0.66f), h * 0.52f)
        // 위로 올라가며 옆으로 둥글게
        cubicTo(x(0.66f), h * 0.30f, x(0.52f), h * 0.24f, x(0.30f), h * 0.24f)
    }
    drawPath(body, color, style = stroke)
    // 화살촉 (옆을 가리킴)
    val head = Path().apply {
        moveTo(x(0.08f), h * 0.24f)
        lineTo(x(0.36f), h * 0.04f)
        lineTo(x(0.36f), h * 0.44f)
        close()
    }
    drawPath(head, color)
}

/** 앱을 내리거나(화면 가림) 이 층이 사라지면 [onRelease]를 부른다 → 손을 뗀 것처럼 로봇카를 세운다 */
@Composable
private fun ReleaseWhenHidden(onRelease: () -> Unit) {
    val release by rememberUpdatedState(onRelease)
    val owner = LocalLifecycleOwner.current
    DisposableEffect(owner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE) release()
        }
        owner.lifecycle.addObserver(observer)
        onDispose {
            owner.lifecycle.removeObserver(observer)
            release()
        }
    }
}

/** 조이스틱 바탕 반지름 (지름 120dp) */
private val STICK_RADIUS = 60.dp
private val ROTATE_SIZE = 56.dp

/** 손잡이가 가운데에서 움직일 수 있는 거리 (바탕 반지름 비율) */
private const val KNOB_TRAVEL = 0.68f

/** 조종 층이 나타날 때 / 조이스틱을 잡을 때 이 크기(비율)에서 통 튀어 커진다 */
private const val APPEAR_FROM = 0.2f
private const val POP_FROM = 0.88f

/** 조이스틱 둘레의 이만큼(배) 안을 누르면 잡은 것으로 본다 (손가락이 살짝 빗나가도 되게) */
private const val GRAB_SLACK = 1.4f

/** 반투명 정도: 쉬는 조이스틱, 누르는 동안 바탕, 누르는 동안 손잡이, 버튼 바탕 (밑 화면이 비쳐 보이게) */
private const val RESTING_ALPHA = 0.35f
private const val TOUCH_ALPHA = 0.55f
private const val KNOB_ALPHA = 0.8f
private const val OVERLAY_BUTTON_ALPHA = 0.45f
private const val ROTATE_ALPHA = 0.28f
private const val END_BUTTON_ALPHA = 0.85f
