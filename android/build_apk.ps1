$ErrorActionPreference = "Stop"

$AndroidDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $AndroidDir
$BuildDir = Join-Path $AndroidDir "build"
$GenDir = Join-Path $BuildDir "gen"
$ClassesDir = Join-Path $BuildDir "classes"
$LibsOut = Join-Path $RootDir "libs"

New-Item -ItemType Directory -Force -Path $BuildDir, $GenDir, $ClassesDir, $LibsOut | Out-Null

# Locate JDK
$JdkBin = $null
if ($env:JAVA_HOME -and (Test-Path (Join-Path $env:JAVA_HOME "bin\keytool.exe"))) {
    $JdkBin = Join-Path $env:JAVA_HOME "bin"
} elseif (Test-Path "C:\Program Files\Android\Android Studio\jbr\bin\keytool.exe") {
    $JdkBin = "C:\Program Files\Android\Android Studio\jbr\bin"
} else {
    $ktCmd = Get-Command keytool.exe -ErrorAction SilentlyContinue
    if ($ktCmd) { $JdkBin = Split-Path -Parent $ktCmd.Source }
}
if (-not $JdkBin) { throw "JDK not found. Set JAVA_HOME or install Android Studio." }
$env:PATH = "$JdkBin;$env:PATH"

# Locate Kotlin compiler (Android Studio plugin, cached zip, or download for CI)
$Kotlinc = "C:\Program Files\Android\Android Studio\plugins\Kotlin\kotlinc\bin\kotlinc.bat"
$KotlinStdlib = "C:\Program Files\Android\Android Studio\plugins\Kotlin\kotlinc\lib\kotlin-stdlib.jar"
if (-not (Test-Path $Kotlinc)) {
    $KcBase = Join-Path $BuildDir "kotlinc"
    $Kotlinc = Join-Path $KcBase "kotlinc\bin\kotlinc.bat"
    $KotlinStdlib = Join-Path $KcBase "kotlinc\lib\kotlin-stdlib.jar"
    if (-not (Test-Path $Kotlinc)) {
        Write-Host "Downloading Kotlin compiler 2.1.20 for CI..."
        $KcZip = Join-Path $BuildDir "kotlin-compiler.zip"
        Invoke-WebRequest -Uri "https://github.com/JetBrains/kotlin/releases/download/v2.1.20/kotlin-compiler-2.1.20.zip" -OutFile $KcZip -UseBasicParsing
        Expand-Archive -Path $KcZip -DestinationPath $KcBase -Force
        Remove-Item $KcZip -Force -ErrorAction SilentlyContinue
    }
}
if (-not (Test-Path $Kotlinc)) { throw "kotlinc.bat not found at $Kotlinc" }
if (-not (Test-Path $KotlinStdlib)) { throw "kotlin-stdlib.jar not found at $KotlinStdlib" }

# Locate Android SDK
$SdkRoot = $env:ANDROID_HOME
if (-not $SdkRoot) { $SdkRoot = $env:ANDROID_SDK_ROOT }
if (-not $SdkRoot -and (Test-Path "C:\Android\android-sdk")) { $SdkRoot = "C:\Android\android-sdk" }
if (-not $SdkRoot) { $SdkRoot = Join-Path $env:LOCALAPPDATA "Android\Sdk" }
if (-not (Test-Path $SdkRoot)) { throw "Android SDK not found at $SdkRoot" }

$PlatDir = Get-ChildItem (Join-Path $SdkRoot "platforms") -Directory | Sort-Object Name -Descending | Select-Object -First 1
if (-not $PlatDir) { throw "No Android SDK platforms installed in $SdkRoot\platforms" }
$AndroidJar = Join-Path $PlatDir.FullName "android.jar"

$BtDir = Get-ChildItem (Join-Path $SdkRoot "build-tools") -Directory | Sort-Object Name -Descending | Select-Object -First 1
if (-not $BtDir) { throw "No Android build-tools installed in $SdkRoot\build-tools" }

$Aapt2 = Join-Path $BtDir.FullName "aapt2.exe"
$D8 = Join-Path $BtDir.FullName "d8.bat"
$ZipAlign = Join-Path $BtDir.FullName "zipalign.exe"
$ApkSigner = Join-Path $BtDir.FullName "apksigner.bat"

# Read VERSION & apk_version_code from version.py
$VerName = "0.0.1+4"
$VerCode = "104"
Push-Location $RootDir
try {
    $verLines = python -c "import version; print(version.VERSION); print(version.apk_version_code())"
    if ($LASTEXITCODE -eq 0 -and $verLines.Count -ge 2) {
        $VerName = $verLines[0].Trim()
        $VerCode = $verLines[1].Trim()
    }
} finally {
    Pop-Location
}
Write-Host "Using Platform: $($PlatDir.Name), Build-Tools: $($BtDir.Name), APK v$VerName (code $VerCode)"

# 1. Compile Android resources
$ResZip = Join-Path $BuildDir "res.zip"
& $Aapt2 compile --dir (Join-Path $AndroidDir "res") -o $ResZip
if ($LASTEXITCODE -ne 0) { throw "aapt2 compile failed" }

$ResApk = Join-Path $BuildDir "res.apk"
& $Aapt2 link -I $AndroidJar --manifest (Join-Path $AndroidDir "AndroidManifest.xml") --replace-version --version-code $VerCode --version-name $VerName -o $ResApk --java $GenDir $ResZip
if ($LASTEXITCODE -ne 0) { throw "aapt2 link failed" }

# 2. Compile Kotlin + generated R.java
$AppJar = Join-Path $BuildDir "app.jar"
$SrcFiles = @(
    (Join-Path $AndroidDir "src\com\startdeck\app\MainActivity.kt"),
    (Join-Path $AndroidDir "src\com\startdeck\app\ApkFileProvider.kt")
)
$RJava = Get-ChildItem $GenDir -Recurse -Filter "R.java" | Select-Object -First 1
if ($RJava) { $SrcFiles += $RJava.FullName }

& $Kotlinc -classpath $AndroidJar -d $AppJar @SrcFiles
if ($LASTEXITCODE -ne 0) { throw "kotlinc failed" }

# 3. Convert to classes.dex
$DexOut = Join-Path $BuildDir "dex"
New-Item -ItemType Directory -Force -Path $DexOut | Out-Null
& $D8 --min-api 21 --lib $AndroidJar --output $DexOut $AppJar $KotlinStdlib
if ($LASTEXITCODE -ne 0) { throw "d8 failed" }

# 4. Package classes.dex into APK
$UnsignedApk = Join-Path $BuildDir "unsigned.apk"
Copy-Item $ResApk $UnsignedApk -Force
& (Join-Path $JdkBin "jar.exe") uf $UnsignedApk -C $DexOut classes.dex
if ($LASTEXITCODE -ne 0) { throw "jar uf failed" }

# 5. Zipalign
$AlignedApk = Join-Path $BuildDir "aligned.apk"
& $ZipAlign -f -p 4 $UnsignedApk $AlignedApk
if ($LASTEXITCODE -ne 0) { throw "zipalign failed" }

# 6. Sign APK (CI secret base64 keystore if provided, otherwise local staging keystore)
$TempCiKeystore = $false
$Keystore = Join-Path $AndroidDir "startdeck-staging.keystore"
$KsPass = "startdeck-staging-key"
$KsAlias = "startdeck-staging"
$KeyPass = "startdeck-staging-key"

$PassFile = Join-Path $AndroidDir "startdeck-staging.pass"
if (Test-Path $PassFile) {
    $KsPass = (Get-Content $PassFile -Raw).Trim()
    $KeyPass = $KsPass
}

if ($env:APK_KEYSTORE_B64 -and $env:APK_KEYSTORE_B64.Trim().Length -gt 0) {
    $Keystore = Join-Path $BuildDir "ci-signing.keystore"
    $cleanB64 = ($env:APK_KEYSTORE_B64 -replace '\s+', '')
    [IO.File]::WriteAllBytes($Keystore, [Convert]::FromBase64String($cleanB64))
    $TempCiKeystore = $true
    if ($env:APK_KEYSTORE_PASS) { $KsPass = $env:APK_KEYSTORE_PASS }
    if ($env:APK_KEY_ALIAS) { $KsAlias = $env:APK_KEY_ALIAS }
    if ($env:APK_KEY_PASS) { $KeyPass = $env:APK_KEY_PASS }
} else {
    if ($env:APK_KEYSTORE_PASS) { $KsPass = $env:APK_KEYSTORE_PASS }
    if ($env:APK_KEY_ALIAS) { $KsAlias = $env:APK_KEY_ALIAS }
    if ($env:APK_KEY_PASS) { $KeyPass = $env:APK_KEY_PASS }
    if (-not (Test-Path $Keystore)) {
        & (Join-Path $JdkBin "keytool.exe") -genkeypair -v -keystore $Keystore -storepass $KsPass -alias $KsAlias -keypass $KeyPass -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=StartDeck Staging,O=StartDeck,C=US"
        if ($LASTEXITCODE -ne 0) { throw "keytool failed" }
    }
}

$OutApk = Join-Path $LibsOut "StartDeck.apk"
try {
    & $ApkSigner sign --ks $Keystore --ks-pass "pass:$KsPass" --ks-key-alias $KsAlias --key-pass "pass:$KeyPass" --out $OutApk $AlignedApk
    if ($LASTEXITCODE -ne 0) { throw "apksigner sign failed" }

    & $ApkSigner verify $OutApk
    if ($LASTEXITCODE -ne 0) { throw "apksigner verify failed" }

    $badging = (& $Aapt2 dump badging $OutApk) | Select-Object -First 2
    if (-not ($badging -match "versionCode='$VerCode'")) {
        throw "APK versionCode mismatch! Expected $VerCode, got: $badging"
    }
} finally {
    if ($TempCiKeystore -and (Test-Path $Keystore)) {
        Remove-Item $Keystore -Force -ErrorAction SilentlyContinue
    }
}

$sizeMB = [math]::Round((Get-Item $OutApk).Length / 1MB, 2)
Write-Host "Built and verified APK: $OutApk ($sizeMB MB)"
