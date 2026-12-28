param(
    [ValidateSet('Debug','Release','Both')]
    [string]$Config = 'Both'
)
$ErrorActionPreference = 'Stop'
$cmakeCommand = Get-Command cmake.exe -ErrorAction SilentlyContinue
if ($cmakeCommand) {
    $cmake = $cmakeCommand.Source
} else {
    $finder = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
    if (!(Test-Path -LiteralPath $finder)) { throw 'Install CMake 3.21+ and Visual Studio 2022 C++ Build Tools.' }
    $install = & $finder -products '*' -latest -version '[17.0,18.0)' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$install) { throw 'No Visual Studio 2022 C++ toolchain found.' }
    $cmake = Join-Path $install 'Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
}
$ctest = Join-Path (Split-Path -Parent $cmake) 'ctest.exe'
$build = Join-Path $PSScriptRoot 'build'
& $cmake -S $PSScriptRoot -B $build -G 'Visual Studio 17 2022' -A x64 -DBUILD_TESTING=ON
if ($LASTEXITCODE -ne 0) { throw 'Configure failed' }
$configs = if ($Config -eq 'Both') { 'Debug','Release' } else { $Config }
foreach ($cfg in $configs) {
    & $cmake --build $build --config $cfg --parallel
    if ($LASTEXITCODE -ne 0) { throw "Build failed: $cfg" }
    & $ctest --test-dir $build -C $cfg --output-on-failure --no-tests=error -j 4
    if ($LASTEXITCODE -ne 0) { throw "Test failed: $cfg" }
}
