// WatchOut Android 프로젝트
// - :gesture  제스처·낙상 판단과 폰 ↔ 워치 ↔ 로봇카 메시지 규약 (순수 Kotlin, 안드로이드 없이 PC에서 테스트 가능). :command를 씀
// - :command  로봇카 명령 한 개의 모양(RobotCommand, #215) + 음성 명령 해석기 + 펫 채팅 엔진 (순수 Kotlin) — #69
// - :wear     Wear OS 워치 앱 (flavor app = 실제 앱, tools = 폰 없이 쓰는 WatchOut 도구 앱, #180)
// - :mobile   폰 앱 (로그인, 보호자 연락처 등록·수정) — #49
pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "watchout"
include(":gesture", ":command", ":wear", ":mobile")
