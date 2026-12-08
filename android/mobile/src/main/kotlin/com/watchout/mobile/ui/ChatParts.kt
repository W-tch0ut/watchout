// 💬 채팅 화면 부품 (#113): 아이콘, 로봇카 프로필 사진, 말풍선 줄, "생각하는 중" 줄, 녹음 음파.

package com.watchout.mobile.ui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.watchout.command.ChatMessage
import com.watchout.command.ChatRole
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

// ── 아이콘 ──

/** SVG 경로 글자로 흰색 24dp 아이콘을 만든다 */
private fun vector(name: String, path: String) = ImageVector.Builder(name, 24.dp, 24.dp, 24f, 24f)
    .addPath(PathParser().parsePathString(path).toNodes(), fill = SolidColor(Color.White))
    .build()

/** 마이크 (Material "Mic") */
val MicIcon: ImageVector by lazy {
    vector(
        "Mic",
        "M12,14c1.66,0 2.99,-1.34 2.99,-3L15,5c0,-1.66 -1.34,-3 -3,-3S9,3.34 9,5v6c0,1.66 1.34,3 3,3z" +
            "M17.3,11c0,3 -2.54,5.1 -5.3,5.1S6.7,14 6.7,11L5,11c0,3.41 2.72,6.23 6,6.72L11,21h2v-3.28c3.28,-0.48 6,-3.3 6,-6.72h-1.7z",
    )
}

/** 정지 (둥근 네모) */
val StopIcon: ImageVector by lazy { vector("Stop", "M7,6h10a1,1 0,0 1,1 1v10a1,1 0,0 1,-1 1h-10a1,1 0,0 1,-1 -1v-10a1,1 0,0 1,1 -1z") }

/** 기본 프로필 그림: 발바닥 (Material "Pets") */
private val PawIcon: ImageVector by lazy {
    vector(
        "Paw",
        "M4.5,9.5m-2.5,0a2.5,2.5 0,1 1,5 0a2.5,2.5 0,1 1,-5 0" +
            "M9,5.5m-2.5,0a2.5,2.5 0,1 1,5 0a2.5,2.5 0,1 1,-5 0" +
            "M15,5.5m-2.5,0a2.5,2.5 0,1 1,5 0a2.5,2.5 0,1 1,-5 0" +
            "M19.5,9.5m-2.5,0a2.5,2.5 0,1 1,5 0a2.5,2.5 0,1 1,-5 0" +
            "M17.34,14.86c-0.87,-1.02 -1.6,-1.89 -2.48,-2.91 -0.46,-0.54 -1.05,-1.08 -1.75,-1.32 -0.11,-0.04 -0.22,-0.07 -0.33,-0.09 " +
            "-0.25,-0.04 -0.52,-0.04 -0.78,-0.04s-0.53,0 -0.79,0.05c-0.11,0.02 -0.22,0.05 -0.33,0.09 -0.7,0.24 -1.28,0.78 -1.75,1.32 " +
            "-0.87,1.02 -1.6,1.89 -2.48,2.91 -1.31,1.31 -2.92,2.76 -2.62,4.79 0.29,1.02 1.02,2.03 2.33,2.32 0.73,0.15 3.06,-0.44 5.54,-0.44" +
            "h0.18c2.48,0 4.81,0.58 5.54,0.44 1.31,-0.29 2.04,-1.31 2.33,-2.32 0.31,-2.04 -1.3,-3.49 -2.61,-4.8z",
    )
}

// ── 프로필 사진 ──

/** 로봇카 프로필 사진. 정하지 않았으면 발바닥 그림 */
@Composable
fun PetAvatarView(image: ImageBitmap?, size: Dp = 40.dp) {
    if (image != null) {
        Image(image, contentDescription = "로봇카", contentScale = ContentScale.Crop, modifier = Modifier.size(size).clip(CircleShape))
    } else {
        Box(
            Modifier.size(size).clip(CircleShape).background(MaterialTheme.colorScheme.primaryContainer),
            contentAlignment = Alignment.Center,
        ) {
            Icon(PawIcon, contentDescription = "로봇카", tint = MaterialTheme.colorScheme.primary, modifier = Modifier.size(size * 0.55f))
        }
    }
}

// ── 말풍선 ──

private val TIME = SimpleDateFormat("a h:mm", Locale.KOREA)

/** 말풍선 옆 시각 ("오후 3:05"). 시각을 모르면(0) 빈 글자 */
fun chatTime(ms: Long): String = if (ms <= 0) "" else TIME.format(Date(ms))

/** 말풍선 한 줄: 펫은 왼쪽(프로필·이름), 나는 오른쪽. 시각은 말풍선 옆 아래 */
@Composable
fun ChatRow(m: ChatMessage, avatar: ImageBitmap?, petName: String) {
    val mine = m.role == ChatRole.USER
    if (mine) {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.End) {
            if (m.fromWatch) {
                Text("워치에서 보냄", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            // 말풍선은 화면의 약 70%까지만 넓어지고 줄을 넘긴다. 시각은 그 옆에 한 줄로
            Row(Modifier.fillMaxWidth(BUBBLE_ROW), verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.End) {
                TimeText(m.timeMs)
                Spacer(Modifier.width(4.dp))
                BubbleBox(mine = true, modifier = Modifier.weight(1f, fill = false)) {
                    Text(m.text, style = MaterialTheme.typography.bodyLarge)
                }
            }
        }
    } else {
        PetRow(avatar, petName, m.timeMs) {
            Text(m.text, style = MaterialTheme.typography.bodyLarge)
            m.commandLabel?.let {
                Text("로봇카: $it", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
            }
        }
    }
}

/** 펫이 답을 생각하는 동안 보이는 말풍선 (점 세 개가 깜빡인다) */
@Composable
fun ThinkingRow(avatar: ImageBitmap?, petName: String, label: String = "생각하는 중") {
    val t = rememberInfiniteTransition(label = "thinking")
    val phase by t.animateFloat(0f, 3f, infiniteRepeatable(tween(900), RepeatMode.Restart), label = "dots")
    PetRow(avatar, petName, timeMs = 0) {
        Text(label + ".".repeat(phase.toInt() + 1), style = MaterialTheme.typography.bodyLarge, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun PetRow(avatar: ImageBitmap?, petName: String, timeMs: Long, content: @Composable () -> Unit) {
    // 프로필 사진 바로 옆에 이름과 말풍선을 붙인다. 말풍선은 화면의 약 70%까지, 시각은 그 옆 한 줄
    Row(Modifier.fillMaxWidth(BUBBLE_ROW), verticalAlignment = Alignment.Top) {
        PetAvatarView(avatar, size = 36.dp)
        Spacer(Modifier.width(6.dp))
        Column(Modifier.weight(1f)) {
            Text(petName, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(verticalAlignment = Alignment.Bottom) {
                BubbleBox(mine = false, modifier = Modifier.weight(1f, fill = false)) { Column { content() } }
                Spacer(Modifier.width(4.dp))
                TimeText(timeMs)
            }
        }
    }
}

/** 말풍선+시각 줄이 차지하는 화면 너비 (나머지는 비워 둬서 말풍선이 너무 길어지지 않게) */
private const val BUBBLE_ROW = 0.86f

@Composable
private fun BubbleBox(mine: Boolean, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    Surface(
        color = if (mine) MaterialTheme.colorScheme.primaryContainer else MaterialTheme.colorScheme.surfaceVariant,
        shape = RoundedCornerShape(16.dp),
        modifier = modifier,
    ) {
        Box(Modifier.padding(horizontal = 12.dp, vertical = 8.dp)) { content() }
    }
}

@Composable
private fun TimeText(ms: Long) {
    val t = chatTime(ms)
    if (t.isNotEmpty()) {
        Text(t, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, softWrap = false)
    }
}

// ── 녹음 ──

/**
 * 녹음 음파: 최근 소리 크기(0~1)를 막대로 그린다 (카카오톡·ChatGPT 음성 입력처럼).
 * @param levels 오래된 것부터 최신까지
 */
@Composable
fun Waveform(levels: List<Float>, modifier: Modifier = Modifier, color: Color = MaterialTheme.colorScheme.primary) {
    Canvas(modifier.height(36.dp)) {
        val n = levels.size.coerceAtLeast(1)
        val gap = 3.dp.toPx()
        val barW = ((size.width - gap * (n - 1)) / n).coerceAtLeast(2f)
        levels.forEachIndexed { i, v ->
            val h = (size.height * (0.12f + 0.88f * v.coerceIn(0f, 1f)))
            drawRoundRect(
                color = color,
                topLeft = Offset(i * (barW + gap), (size.height - h) / 2),
                size = Size(barW, h),
                cornerRadius = CornerRadius(barW / 2, barW / 2),
            )
        }
    }
}

/** 녹음 중 줄: 음파 + 시간 */
@Composable
fun RecordingBar(levels: List<Float>, seconds: Int, modifier: Modifier = Modifier) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(Modifier.size(8.dp).clip(CircleShape).background(MaterialTheme.colorScheme.error))
        Waveform(levels, Modifier.weight(1f))
        Text("%d:%02d".format(seconds / 60, seconds % 60), style = MaterialTheme.typography.labelLarge)
    }
}
