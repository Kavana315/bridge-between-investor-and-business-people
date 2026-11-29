$ErrorActionPreference = "Stop"

$javaHome = $env:JAVA_HOME
if ([string]::IsNullOrWhiteSpace($javaHome) -or
    -not (Test-Path (Join-Path $javaHome "bin\java.exe"))) {
    throw "Set JAVA_HOME to an installed JDK 17-21 before building."
}

$javaReleaseFile = Join-Path $javaHome "release"
if (-not (Test-Path $javaReleaseFile)) {
    throw "JAVA_HOME does not point to a JDK installation: $javaHome"
}
$javaVersionLine = Select-String -Path $javaReleaseFile -Pattern '^JAVA_VERSION=' |
    Select-Object -First 1 -ExpandProperty Line
$versionMatch = [regex]::Match($javaVersionLine, '^JAVA_VERSION="(?:1\.)?(\d+)')
if (-not $versionMatch.Success) {
    throw "Could not determine the Java version under JAVA_HOME."
}
$javaMajor = [int]$versionMatch.Groups[1].Value
if ($javaMajor -lt 17 -or $javaMajor -gt 21) {
    throw "This Gradle build requires JDK 17-21; JAVA_HOME currently points to Java $javaMajor."
}

$sdkRoot = $env:ANDROID_HOME
if ([string]::IsNullOrWhiteSpace($sdkRoot)) {
    $sdkRoot = $env:ANDROID_SDK_ROOT
}
if ([string]::IsNullOrWhiteSpace($sdkRoot)) {
    throw "Set ANDROID_HOME to the Android command-line SDK installation folder."
}

$requiredSdkFiles = @(
    (Join-Path $sdkRoot "platforms\android-35\android.jar"),
    (Join-Path $sdkRoot "build-tools\35.0.0\aapt2.exe")
)
foreach ($file in $requiredSdkFiles) {
    if (-not (Test-Path $file)) {
        throw "Android SDK component missing: $file. Install Android SDK Platform 35 and Build-Tools 35.0.0 with sdkmanager."
    }
}

$projectDirectory = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $projectDirectory
try {
    & (Join-Path $projectDirectory "gradlew.bat") assembleDebug
    if ($LASTEXITCODE -ne 0) {
        throw "Gradle failed to build the APK (exit code $LASTEXITCODE)."
    }
} finally {
    Pop-Location
}

$apkPath = Join-Path $projectDirectory "app\build\outputs\apk\debug\app-debug.apk"
if (-not (Test-Path $apkPath)) {
    throw "Gradle completed but the expected APK was not created: $apkPath"
}
Write-Output "APK created: $apkPath"
