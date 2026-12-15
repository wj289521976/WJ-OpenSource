<#
.SYNOPSIS
    Build a XiaoChen Android APK using the manual toolchain (no Gradle).

.DESCRIPTION
    Pipeline: javac -> jar -> d8 -> aapt2 link -> pack dex + native libs ->
    zipalign -> apksigner.

    All dependencies live inside the project:
      - JDK 17
      - Android SDK build-tools 33.0.2 and platform android-28
      - optional: sherpa-onnx classes.jar + kotlin-stdlib + armeabi-v7a .so files
      - optional: concentus (pure-Java Opus) jar

    This script is intentionally ASCII-only (no non-ASCII literals) so that
    Windows PowerShell 5.1 reads it correctly regardless of BOM. The tools
    directory (whose name contains non-ASCII characters) is located by
    scanning the project root for the one that contains the JDK.

.PARAMETER App
    Name of the app source directory under the client folder (app-kws,
    app-opustest, app-xiaochen, ...).

.PARAMETER Out
    Output APK file name, written to the client build/ folder.

.PARAMETER WithSherpa
    Include sherpa-onnx (classes.jar + kotlin-stdlib + armv7 native libs).

.PARAMETER WithConcentus
    Include the concentus pure-Java Opus codec jar.

.PARAMETER ExtraJars
    Additional jar paths to put on the javac classpath and into the dex.

.EXAMPLE
    .\build.ps1 -App app-opustest -Out xiaochen-opus-test.apk -WithConcentus
    .\build.ps1 -App app-xiaochen -Out xiaochen.apk -WithSherpa -WithConcentus
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$App,
    [Parameter(Mandatory)][string]$Out,
    [switch]$WithSherpa,
    [switch]$WithConcentus,
    [string[]]$ExtraJars = @(),
    [string]$Root = (Split-Path $PSScriptRoot -Parent),
    [string]$VersionName = '0.1.0',
    [int]$VersionCode = 1
)

$ErrorActionPreference = 'Stop'

$client  = $PSScriptRoot
$appDir  = Join-Path $client $App

# Locate the tools directory (its name contains non-ASCII characters).
$tools = $null
foreach ($d in (Get-ChildItem $Root -Directory)) {
    if (Test-Path (Join-Path $d.FullName 'android\jdk\jdk-17.0.2')) {
        $tools = $d.FullName
        break
    }
}
if (-not $tools) { throw "cannot locate tools directory under $Root" }

$android = Join-Path $tools 'android'
$jdk     = Join-Path $android 'jdk\jdk-17.0.2'
$bt      = Join-Path $android 'sdk\build-tools\33.0.2'
$androidJar = Join-Path $android 'sdk\platforms\android-28\android.jar'

$aarClasses = Join-Path $tools '_tmp\aar\classes.jar'
$aarJni     = Join-Path $tools '_tmp\aar\jni\armeabi-v7a'
$kotlinJar  = Join-Path $tools '_tmp\dl\kotlin-stdlib.jar'
$concentusJar = Join-Path $tools '_tmp\dl\concentus-1.0.2.jar'

$build    = Join-Path $client 'build'
$classes  = Join-Path $build 'classes'
$dexDir   = Join-Path $build 'dex'
$appJar   = Join-Path $build 'app-classes.jar'
$unsigned = Join-Path $build 'app-unsigned.apk'
$aligned  = Join-Path $build 'app-aligned.apk'
$final    = Join-Path $build $Out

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
    if (-not (Test-Path $path)) { throw "missing $what : $path" }
}

<#
    Run an external program. PS 5.1 with ErrorActionPreference=Stop treats child
    stderr as a terminating error, while aapt2/javac write hints to stderr.
    We only look at the exit code.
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

if ($WithConcentus) {
    Need $concentusJar 'concentus jar'
    $ExtraJars += $concentusJar
}

Step 'check dependencies'
Need $jdk 'JDK'
Need $bt 'build-tools'
Need $androidJar 'android.jar'
Need $appDir 'app source dir'
if ($WithSherpa) {
    Need $aarClasses 'sherpa classes.jar'
    Need $aarJni 'sherpa jni'
    Need $kotlinJar 'kotlin-stdlib'
}
foreach ($j in $ExtraJars) { Need $j 'extra jar' }
Write-Host '    all ready'

Step 'clean outputs'
Remove-Item -Recurse -Force $classes, $dexDir -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $classes, $dexDir, $build | Out-Null
Remove-Item -Force $appJar, $unsigned, $aligned, $final -ErrorAction SilentlyContinue

Step 'javac compile'
$srcFiles = @(Get-ChildItem -Path (Join-Path $appDir 'src') -Recurse -Filter *.java |
    Select-Object -ExpandProperty FullName)
Write-Host "    sources: $($srcFiles.Count)"
$cp = $androidJar
if ($WithSherpa) { $cp = $androidJar + ';' + $aarClasses + ';' + $kotlinJar }
foreach ($j in $ExtraJars) { $cp += ';' + $j }
$code = Invoke-Native -Exe $javac -Arguments (@(
    '-encoding', 'UTF-8', '-source', '8', '-target', '8', '-nowarn',
    '-cp', $cp, '-d', $classes
) + $srcFiles)
if ($code -ne 0) { throw "javac failed ($code)" }
$classCount = (Get-ChildItem -Recurse $classes -Filter *.class).Count
Write-Host "    class files: $classCount"

Step 'jar package (d8 only accepts jar)'
$code = Invoke-Native -Exe $jarExe -Arguments @('cf', $appJar, '-C', $classes, '.')
if ($code -ne 0) { throw "jar failed ($code)" }

Step 'd8 to dex'
$d8Inputs = @($appJar)
if ($WithSherpa) { $d8Inputs = @($appJar, $aarClasses, $kotlinJar) }
foreach ($j in $ExtraJars) { $d8Inputs += $j }
$code = Invoke-Native -Exe $java -Arguments (@(
    '-cp', (Join-Path $bt 'lib\d8.jar'), 'com.android.tools.r8.D8',
    '--release', '--min-api', '28',
    '--lib', $androidJar,
    '--output', $dexDir
) + $d8Inputs)
if ($code -ne 0) { throw "d8 failed ($code)" }
$dexFile = Join-Path $dexDir 'classes.dex'
Need $dexFile 'classes.dex'
Write-Host ("    classes.dex = {0:N1} MB" -f ((Get-Item $dexFile).Length / 1MB))

Step 'aapt2 link (base APK)'
$code = Invoke-Native -Exe (Join-Path $bt 'aapt2.exe') -Arguments @(
    'link', '-o', $unsigned, '-I', $androidJar,
    '--manifest', (Join-Path $appDir 'AndroidManifest.xml'),
    '--min-sdk-version', '28', '--target-sdk-version', '28',
    '--version-code', "$VersionCode", '--version-name', $VersionName
)
if ($code -ne 0) { throw "aapt2 link failed ($code)" }

Step 'pack dex and native libs'
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($unsigned, 'Update')
try {
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
        $zip, $dexFile, 'classes.dex', 'Optimal') | Out-Null
    if ($WithSherpa) {
        $sos = @(Get-ChildItem -Path $aarJni -Filter *.so)
        foreach ($so in $sos) {
            [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
                $zip, $so.FullName, "lib/armeabi-v7a/$($so.Name)", 'Optimal') | Out-Null
        }
        Write-Host "    native libs: $($sos.Count)"
    }
} finally {
    $zip.Dispose()
}

Step 'zipalign'
$code = Invoke-Native -Exe (Join-Path $bt 'zipalign.exe') -Arguments @('-f', '-p', '4', $unsigned, $aligned)
if ($code -ne 0) { throw "zipalign failed ($code)" }

Step 'sign'
if (-not (Test-Path $keystore)) {
    Write-Host "    generating keystore: $keystore"
    $code = Invoke-Native -Exe $keytool -Arguments @(
        '-genkeypair', '-keystore', $keystore, '-alias', $ksAlias,
        '-keyalg', 'RSA', '-keysize', '2048', '-validity', '10000',
        '-storepass', $ksPass, '-keypass', $ksPass,
        '-dname', 'CN=XiaoChen, OU=Home, O=XiaoChen, L=Local, ST=Local, C=CN',
        '-noprompt'
    ) -Quiet
    if ($code -ne 0) { throw "keytool failed ($code)" }
}
$code = Invoke-Native -Exe $java -Arguments @(
    '-jar', (Join-Path $bt 'lib\apksigner.jar'), 'sign',
    '--ks', $keystore, '--ks-key-alias', $ksAlias,
    '--ks-pass', "pass:$ksPass", '--key-pass', "pass:$ksPass",
    '--min-sdk-version', '28', '--out', $final, $aligned
)
if ($code -ne 0) { throw "apksigner failed ($code)" }

Step 'verify artifact'
$code = Invoke-Native -Exe $java -Arguments @(
    '-jar', (Join-Path $bt 'lib\apksigner.jar'), 'verify', '--print-certs', $final
) -Quiet
if ($code -ne 0) { throw "signature verify failed ($code)" }
Write-Host '    signature valid'

Write-Host ("`nAPK: {0}  ({1:N1} MB)" -f $final, ((Get-Item $final).Length / 1MB)) -ForegroundColor Green
