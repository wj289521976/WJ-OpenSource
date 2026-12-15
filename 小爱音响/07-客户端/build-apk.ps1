<#
.SYNOPSIS
    构建「小宸AI 唤醒率测试」APK（不依赖 Gradle / Android Studio）。

.DESCRIPTION
    手工流水线：javac → jar → d8 → aapt2 link → 打包 dex/so → zipalign → apksigner。
    本机没有 Gradle，验证阶段也不值得为它引入一整套构建系统，所以直接调 SDK 工具链。

    依赖（都已放在项目内）：
      01-工具\android\jdk\jdk-17.0.2
      01-工具\android\sdk\build-tools\33.0.2
      01-工具\android\sdk\platforms\android-28\android.jar
      01-工具\_tmp\aar\jni\armeabi-v7a\*.so      sherpa-onnx 运行库
      01-工具\_tmp\aar\classes.jar               sherpa-onnx 官方 Kotlin API 编译产物
      01-工具\_tmp\dl\kotlin-stdlib.jar          上面那些类的运行时依赖

    注意：本项目路径含中文，aapt2 会往 stderr 打一条 "Failed to stat ... android.jar" 的
    无害警告（实际 framework 已正确加载，theme 能解析成真实资源 ID）。所以所有外部工具
    都走 Invoke-Native，不把 stderr 当致命错误。

.EXAMPLE
    .\build-apk.ps1
#>
[CmdletBinding()]
param(
    [string]$Root = (Split-Path $PSScriptRoot -Parent)
)

$ErrorActionPreference = 'Stop'

$client  = Join-Path $Root '07-客户端'
$appDir  = Join-Path $client 'app-kws'
$tools   = Join-Path $Root '01-工具'
$android = Join-Path $tools 'android'
$jdk     = Join-Path $android 'jdk\jdk-17.0.2'
$bt      = Join-Path $android 'sdk\build-tools\33.0.2'
$androidJar = Join-Path $android 'sdk\platforms\android-28\android.jar'

$aarClasses = Join-Path $tools '_tmp\aar\classes.jar'
$aarJni     = Join-Path $tools '_tmp\aar\jni\armeabi-v7a'
$kotlinJar  = Join-Path $tools '_tmp\dl\kotlin-stdlib.jar'

$build    = Join-Path $client 'build'
$classes  = Join-Path $build 'classes'
$dexDir   = Join-Path $build 'dex'
$appJar   = Join-Path $build 'app-classes.jar'
$unsigned = Join-Path $build 'app-unsigned.apk'
$aligned  = Join-Path $build 'app-aligned.apk'
$final    = Join-Path $client 'build\xiaochen-kws-test.apk'

$keystore = Join-Path $Root '_private\xiaochen-debug.keystore'
$ksPass   = 'xiaochen'
$ksAlias  = 'xiaochen'

$java    = Join-Path $jdk 'bin\java.exe'
$javac   = Join-Path $jdk 'bin\javac.exe'
$jarExe  = Join-Path $jdk 'bin\jar.exe'
$keytool = Join-Path $jdk 'bin\keytool.exe'
$env:JAVA_HOME = $jdk

function Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }

function Need($path, $what) {
    if (-not (Test-Path $path)) { throw "缺少$what`: $path" }
}

<#
  调用外部程序。
  PowerShell 5.1 在 ErrorActionPreference=Stop 时会把子进程的 stderr 当成终止性错误，
  而 aapt2/javac 都会往 stderr 写提示。这里降级处理，只看退出码。
#>
function Invoke-Native {
    param(
        [Parameter(Mandatory)][string]$Exe,
        [Parameter(Mandatory)][string[]]$Arguments,
        [switch]$Quiet
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @Arguments 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if (-not $Quiet -and $out) {
        $out | ForEach-Object { Write-Host "    $_" -ForegroundColor DarkGray }
    }
    return $code
}

Step '检查依赖'
Need $jdk        'JDK'
Need $bt         'Android build-tools'
Need $androidJar 'android.jar'
Need $aarClasses 'sherpa-onnx classes.jar'
Need $aarJni     'sherpa-onnx jni 库'
Need $kotlinJar  'kotlin-stdlib'
Write-Host '    全部就绪'

Step '清理输出'
Remove-Item -Recurse -Force $classes, $dexDir -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $classes, $dexDir, $build | Out-Null
Remove-Item -Force $appJar, $unsigned, $aligned, $final -ErrorAction SilentlyContinue
Remove-Item -Force (Join-Path $build 'test.apk') -ErrorAction SilentlyContinue

Step 'javac 编译'
$srcFiles = @(Get-ChildItem -Path (Join-Path $appDir 'src') -Recurse -Filter *.java |
    Select-Object -ExpandProperty FullName)
Write-Host "    源文件: $($srcFiles.Count) 个"
$cp = $androidJar + ';' + $aarClasses + ';' + $kotlinJar
$code = Invoke-Native -Exe $javac -Arguments (@(
    '-encoding', 'UTF-8', '-source', '8', '-target', '8', '-nowarn',
    '-cp', $cp, '-d', $classes
) + $srcFiles)
if ($code -ne 0) { throw "javac 失败 ($code)" }
$classCount = (Get-ChildItem -Recurse $classes -Filter *.class).Count
Write-Host "    class 文件: $classCount 个"

Step 'jar 打包（d8 只吃 jar）'
$code = Invoke-Native -Exe $jarExe -Arguments @('cf', $appJar, '-C', $classes, '.')
if ($code -ne 0) { throw "jar 失败 ($code)" }

Step 'd8 转 dex'
$code = Invoke-Native -Exe $java -Arguments @(
    '-cp', (Join-Path $bt 'lib\d8.jar'), 'com.android.tools.r8.D8',
    '--release', '--min-api', '28',
    '--lib', $androidJar,
    '--output', $dexDir,
    $appJar, $aarClasses, $kotlinJar
)
if ($code -ne 0) { throw "d8 失败 ($code)" }
$dexFile = Join-Path $dexDir 'classes.dex'
Need $dexFile 'classes.dex'
Write-Host ("    classes.dex = {0:N1} MB" -f ((Get-Item $dexFile).Length / 1MB))

Step 'aapt2 link（基础 APK）'
$code = Invoke-Native -Exe (Join-Path $bt 'aapt2.exe') -Arguments @(
    'link', '-o', $unsigned, '-I', $androidJar,
    '--manifest', (Join-Path $appDir 'AndroidManifest.xml'),
    '--min-sdk-version', '28', '--target-sdk-version', '28',
    '--version-code', '1', '--version-name', '0.1.0'
)
if ($code -ne 0) { throw "aapt2 link 失败 ($code)" }

Step '装入 dex 与 native 库'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($unsigned, 'Update')
try {
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
        $zip, $dexFile, 'classes.dex', 'Optimal') | Out-Null
    $sos = @(Get-ChildItem -Path $aarJni -Filter *.so)
    foreach ($so in $sos) {
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $zip, $so.FullName, "lib/armeabi-v7a/$($so.Name)", 'Optimal') | Out-Null
    }
    Write-Host "    native 库: $($sos.Count) 个"
} finally {
    $zip.Dispose()
}

Step 'zipalign'
$code = Invoke-Native -Exe (Join-Path $bt 'zipalign.exe') -Arguments @('-f', '-p', '4', $unsigned, $aligned)
if ($code -ne 0) { throw "zipalign 失败 ($code)" }

Step '签名'
if (-not (Test-Path $keystore)) {
    Write-Host "    生成签名证书: $keystore"
    $code = Invoke-Native -Exe $keytool -Arguments @(
        '-genkeypair', '-keystore', $keystore, '-alias', $ksAlias,
        '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
        '-storepass', $ksPass, '-keypass', $ksPass,
        '-dname', 'CN=XiaoChen, OU=Home, O=XiaoChen, L=Local, ST=Local, C=CN',
        '-noprompt'
    ) -Quiet
    if ($code -ne 0) { throw "keytool 失败 ($code)" }
}
$code = Invoke-Native -Exe $java -Arguments @(
    '-jar', (Join-Path $bt 'lib\apksigner.jar'), 'sign',
    '--ks', $keystore, '--ks-key-alias', $ksAlias,
    '--ks-pass', "pass:$ksPass", '--key-pass', "pass:$ksPass",
    '--min-sdk-version', '28', '--out', $final, $aligned
)
if ($code -ne 0) { throw "apksigner 失败 ($code)" }

Step '校验产物'
$code = Invoke-Native -Exe $java -Arguments @(
    '-jar', (Join-Path $bt 'lib\apksigner.jar'), 'verify', '--print-certs', $final
) -Quiet
if ($code -ne 0) { throw "签名校验失败 ($code)" }
Write-Host '    签名有效'

Write-Host ("`nAPK: {0}  ({1:N1} MB)" -f $final, ((Get-Item $final).Length / 1MB)) -ForegroundColor Green
