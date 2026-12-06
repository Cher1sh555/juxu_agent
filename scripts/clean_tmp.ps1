﻿# 清理仓库根目录下由 pytest / tempfile 回退产生的临时目录/文件。
# 默认 dry-run：只打印清单，不删除；确认后加 -Execute 才真正删除。
#
# 用法：
#   .\scripts\clean_tmp.ps1            # 预览将被删除的目录
#   .\scripts\clean_tmp.ps1 -Execute   # 确认后执行删除
param(
    [switch]$Execute
)

$ErrorActionPreference = "Stop"

# 仓库根目录 = 本脚本所在目录的上一级
$root = Split-Path -Parent $PSScriptRoot

# 只匹配这两类名字（不做全仓通配）：
#   1) tmp 前缀 + 至少 6 位随机串，或 pytest-of- 前缀
#   2) 8 位小写字母/数字/下划线的随机串（tempfile 回退目录）
$patternTmp = '^(tmp[0-9a-z_]{6,}|pytest-of-)'
$patternRand = '^[a-z0-9_]{8}$'

# 安全兜底：即使名字满足上面的规则，也绝不碰项目自身目录
# （例如 frontend 恰好是 8 位小写字母，会被 patternRand 命中）
$keep = @('app', 'frontend', 'tests', 'scripts', 'data', 'docs', 'reports', 'logs', 'assets')

$targets = @(
    Get-ChildItem -LiteralPath $root -Force |
        Where-Object {
            ($_.Name -match $patternTmp -or $_.Name -match $patternRand) -and
            ($keep -notcontains $_.Name)
        }
)

if ($targets.Count -eq 0) {
    Write-Host "No temp directories found."
    exit 0
}

Write-Host ("Matched {0} temp entries (root: {1}):" -f $targets.Count, $root)
$targets | ForEach-Object { Write-Host ("  - " + $_.Name) }

if (-not $Execute) {
    Write-Host ""
    Write-Host "Dry-run only. Nothing deleted."
    Write-Host "Run .\scripts\clean_tmp.ps1 -Execute to delete them."
    exit 0
}

$failed = @()
foreach ($dir in $targets) {
    try {
        Remove-Item -LiteralPath $dir.FullName -Recurse -Force -ErrorAction Stop
        Write-Host ("deleted: " + $dir.Name)
    }
    catch {
        $failed += $dir.Name
        Write-Host ("locked: " + $dir.Name)
    }
}

if ($failed.Count -gt 0) {
    Write-Host ""
    Write-Host "Locked directories (need ownership takeover):"
    $failed | ForEach-Object { Write-Host ("  - " + $_) }
    Write-Host ""
    Write-Host "Run these in an elevated PowerShell, then rerun this script:"
    Write-Host '  takeown /f "<dir>" /r /d y'
    Write-Host ('  icacls "<dir>" /grant ' + $env:USERNAME + ':F /t')
}
