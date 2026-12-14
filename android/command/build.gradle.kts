// 로봇카 명령 한 개의 모양(RobotCommand, 모든 명령이 이것 #215)과 "말 → 명령" 해석기, 펫 채팅 대화 엔진을 담은 순수 Kotlin 모듈 (#69, #113).
// 안드로이드에 의존하지 않아서 PC(JVM)에서 바로 단위 테스트할 수 있다. 다른 모듈에 기대지 않는다.
// :gesture가 api로 가져다 쓰고(CarCommand 이름표가 RobotCommand를 든다), 워치 앱(:wear)·폰 앱(:mobile)도 쓴다.
import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlin.jvm)
    // Android Lint를 순수 Kotlin 모듈에도 돌린다 (CI :gesture:lint·:command:lint, #261)
    alias(libs.plugins.android.lint)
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
