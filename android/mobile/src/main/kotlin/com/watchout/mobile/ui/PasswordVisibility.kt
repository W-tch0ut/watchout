// 비밀번호 보기/숨기기 눈 아이콘 버튼 (#191). 로그인·백업 비밀번호 칸이 같이 쓴다.

package com.watchout.mobile.ui

import androidx.compose.foundation.text.input.TextObfuscationMode
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp

/**
 * 비밀번호를 보여줄지 숨길지에 따라 달라지는 값들 (화면 없이 테스트할 수 있게 따로 모았다).
 * 기본은 숨김이다. 누르면 보이고, 다시 누르면 숨긴다.
 */
object PasswordVisibility {
    /** 로그인 칸(OutlinedSecureTextField)용: 보이기 = 그대로, 숨기기 = 마지막 글자만 잠깐 보였다가 ● */
    fun obfuscation(visible: Boolean): TextObfuscationMode =
        if (visible) TextObfuscationMode.Visible else TextObfuscationMode.RevealLastTyped

    /** 백업 비밀번호 칸(OutlinedTextField)용: 보이기 = 그대로, 숨기기 = 전부 ● */
    fun transformation(visible: Boolean): VisualTransformation =
        if (visible) VisualTransformation.None else PasswordVisualTransformation()

    /**
     * 버튼 설명 (화면 낭독기가 읽는다). 버튼을 누르면 **일어날 일**을 말한다.
     * 지금 보이면 "숨기기", 숨겨져 있으면 "보기".
     */
    fun description(visible: Boolean): String = if (visible) "비밀번호 숨기기" else "비밀번호 보기"
}

/**
 * 입력칸 오른쪽(trailingIcon)에 넣는 눈 아이콘 버튼.
 * 아이콘은 **누르면 될 상태**를 보여준다: 숨겨져 있으면 눈(보기), 보이면 빗금 친 눈(숨기기).
 */
@Composable
fun PasswordVisibilityButton(visible: Boolean, onToggle: () -> Unit) {
    IconButton(onClick = onToggle) {
        Icon(
            imageVector = if (visible) EyeOffIcon else EyeIcon,
            contentDescription = PasswordVisibility.description(visible),
        )
    }
}

// Material Icons "Visibility" / "VisibilityOff" 모양 (Apache 2.0).
// 아이콘 라이브러리(material-icons-extended)를 통째로 넣지 않으려고 두 개만 직접 그린다.
private val EyeIcon: ImageVector by lazy {
    icon(
        "Eye",
        "M12,4.5C7,4.5 2.73,7.61 1,12c1.73,4.39 6,7.5 11,7.5s9.27,-3.11 11,-7.5c-1.73,-4.39 -6,-7.5 -11,-7.5z" +
            "M12,17c-2.76,0 -5,-2.24 -5,-5s2.24,-5 5,-5 5,2.24 5,5 -2.24,5 -5,5z" +
            "M12,9c-1.66,0 -3,1.34 -3,3s1.34,3 3,3 3,-1.34 3,-3 -1.34,-3 -3,-3z",
    )
}

private val EyeOffIcon: ImageVector by lazy {
    icon(
        "EyeOff",
        "M12,7c2.76,0 5,2.24 5,5 0,0.65 -0.13,1.26 -0.36,1.83l2.92,2.92c1.51,-1.26 2.7,-2.89 3.43,-4.75" +
            " -1.73,-4.39 -6,-7.5 -11,-7.5 -1.4,0 -2.74,0.25 -3.98,0.7l2.16,2.16C10.74,7.13 11.35,7 12,7z" +
            "M2,4.27l2.28,2.28 0.46,0.46C3.08,8.3 1.78,10.02 1,12c1.73,4.39 6,7.5 11,7.5 1.55,0 3.03,-0.3" +
            " 4.38,-0.84l0.42,0.42L19.73,22 21,20.73 3.27,3 2,4.27z" +
            "M7.53,9.8l1.55,1.55c-0.05,0.21 -0.08,0.43 -0.08,0.65 0,1.66 1.34,3 3,3 0.22,0 0.44,-0.03" +
            " 0.65,-0.08l1.55,1.55c-0.67,0.33 -1.41,0.53 -2.2,0.53 -2.76,0 -5,-2.24 -5,-5 0,-0.79 0.2,-1.53 0.53,-2.2z" +
            "M11.84,9.02l3.15,3.15 0.02,-0.16c0,-1.66 -1.34,-3 -3,-3l-0.17,0.01z",
    )
}

/** 24×24 크기 SVG 경로 글자로 아이콘을 만든다. 색은 Icon이 테마 색으로 칠한다. */
private fun icon(name: String, path: String): ImageVector =
    ImageVector.Builder(
        name = name,
        defaultWidth = 24.dp,
        defaultHeight = 24.dp,
        viewportWidth = 24f,
        viewportHeight = 24f,
    ).addPath(pathData = addPathNodes(path), fill = SolidColor(Color.Black)).build()
