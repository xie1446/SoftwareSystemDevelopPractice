# 历史启动器源码：对应根目录「启动系统.exe」已于 2026-12-19 删除；
# 当前启动方式为根目录「启动Docker部署.bat」/「停止Docker部署.bat」。
# 原用途：编译根目录的「启动系统.exe」。
# 依赖 Windows 自带的 .NET Framework 4.x 编译器，不需要安装额外工具。
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    $csc = "C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
}
if (-not (Test-Path $csc)) {
    throw "未找到 csc.exe，请安装 .NET Framework 4.x"
}
$source = Join-Path $root "tools\launcher\Program.cs"
$output = Join-Path $root "启动系统.exe"
& $csc /nologo /codepage:65001 /target:winexe /out:"$output" `
    /r:System.Windows.Forms.dll /r:System.Drawing.dll "$source"
if ($LASTEXITCODE -ne 0) { throw "编译失败，退出码 $LASTEXITCODE" }
Write-Host "已生成：$output"