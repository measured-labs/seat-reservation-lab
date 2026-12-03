plugins {
    kotlin("jvm")
    kotlin("plugin.spring")
    kotlin("plugin.jpa")
    id("org.springframework.boot")
    id("io.spring.dependency-management")
}

group = "com.jun.labs"
version = "0.0.1-SNAPSHOT"

java {
    toolchain {
        languageVersion = JavaLanguageVersion.of(21)
    }
}

repositories {
    mavenCentral()
}

// Boot 3.5.5 BOM의 Testcontainers 1.21.3은 Docker API 1.32로 요청해 Docker Engine 29(최소 1.44)에서 연결 실패 — 1.21.4로 올린다.
extra["testcontainers.version"] = "1.21.4"

dependencies {
    implementation(project(":reconcile-core"))
    implementation("org.springframework.boot:spring-boot-starter-web")
    implementation("org.springframework.boot:spring-boot-starter-data-jpa")
    implementation("org.springframework.boot:spring-boot-starter-actuator")
    // ADR-003 Redis 전략(선점 관문 SET NX · 분산락) — Redis는 그 전략일 때만 연결한다
    implementation("org.springframework.boot:spring-boot-starter-data-redis")
    implementation("org.redisson:redisson:4.8.0")
    implementation("org.flywaydb:flyway-core")
    implementation("org.flywaydb:flyway-database-postgresql")
    // ADR-015 R15-8: 유니크 위반 판정이 PSQLException.serverErrorMessage.constraint(제약 이름)를 본다 — 컴파일에도 필요(runtimeOnly → implementation · 산출물 jar는 같다)
    implementation("org.postgresql:postgresql")
    implementation("com.fasterxml.jackson.module:jackson-module-kotlin")
    implementation("org.jetbrains.kotlin:kotlin-reflect")
    testImplementation("org.springframework.boot:spring-boot-starter-test")
    // ADR-017 명세 부록 A — 앱 ↔ 흉내 PG 통합 테스트가 mock-pg를 같은 JVM 랜덤 포트로 띄운다
    testImplementation(project(":mock-pg"))
    testImplementation("org.jetbrains.kotlin:kotlin-test-junit5")
    testImplementation("org.springframework.boot:spring-boot-testcontainers")
    testImplementation("org.testcontainers:junit-jupiter")
    testImplementation("org.testcontainers:postgresql")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

allOpen {
    annotation("jakarta.persistence.Entity")
    annotation("jakarta.persistence.MappedSuperclass")
    annotation("jakarta.persistence.Embeddable")
}

kotlin {
    compilerOptions {
        freeCompilerArgs.addAll("-Xjsr305=strict")
    }
}

tasks.withType<Test> {
    useJUnitPlatform()
    // ADR-017 테스트가 설정 조합별 컨텍스트(캐시 최대 32)와 같은 JVM의 흉내 PG를 더해 기본 512m를 넘긴다
    maxHeapSize = "2g"
    // 컨텍스트마다 생기는 MeterRegistry를 전역 Metrics.globalRegistry에 묶지 않는다(Boot 기본 true — 컨텍스트가 닫혀도 전역에서 빼지 않는다).
    // 묶으면 강한 참조 게이지(CompensationScheduling 등)를 거쳐 닫힌 컨텍스트 전체가 JVM 끝까지 남아 전체 시험이 힙 부족으로 끝나지 않았다(task 02a-leak · 힙 덤프 GC root).
    // test 프로필 yml이 아니라 시스템 속성인 까닭: spring.config.location으로 프로필을 빼고 띄우는 기동 시험도 덮어야 한다. 전역 Metrics 정적 API 사용처는 없다.
    systemProperty("management.metrics.use-global-registry", "false")
}

// 폴더를 main-app/으로 옮겨도 산출물은 이동 전과 같게 둔다(task 04b — 동작 무변경):
// jar 이름(Dockerfile·하네스) · 매니페스트 Implementation-Title · Kotlin 모듈 이름(META-INF/*.kotlin_module · internal 멤버 JVM 이름)은 기본값이 프로젝트 이름을 따른다.
tasks.bootJar {
    archiveBaseName = "seat-reservation-lab"
    manifest { attributes("Implementation-Title" to "seat-reservation-lab") }
}
tasks.named<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>("compileKotlin") {
    compilerOptions.moduleName = "seat-reservation-lab"
}
tasks.named<org.jetbrains.kotlin.gradle.tasks.KotlinCompile>("compileTestKotlin") {
    compilerOptions.moduleName = "seat-reservation-lab_test"
}
base { archivesName = "seat-reservation-lab" }   // plain jar 이름도 이동 전과 같게
