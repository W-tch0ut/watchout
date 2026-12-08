// 로봇카 명령 메시지와 "말 → 명령" 해석기, 펫 채팅 대화 엔진을 담은 순수 Kotlin 모듈 (#69, #113).
// 안드로이드에 의존하지 않아서 PC(JVM)에서 바로 단위 테스트할 수 있다.
// 워치 앱(:wear, 음성 명령)과 폰 앱(:mobile, 펫 채팅)이 가져다 쓴다. 제스처·버튼 명령은 :gesture의 CarCommand.
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlin.jvm)
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

dependencies {
    testImplementation(libs.junit.jupiter)
    testImplementation(libs.kotlinx.coroutines.test) // 펫 채팅(#113)의 suspend 함수 테스트
    testRuntimeOnly(libs.junit.platform.launcher)
}

tasks.test {
    useJUnitPlatform()
    testLogging { events("passed", "failed", "skipped") }
}
