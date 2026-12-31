#Requires -Version 7.0
[CmdletBinding()]
param(
    [switch]$Resume,
    [switch]$Start,
    [switch]$Backfill,
    [string]$CatalogPath = (Join-Path (Split-Path $PSScriptRoot) 'chapters.json'),
    [string[]]$SectionOrder = @('专业理论', '基本技能', '公共理论'),
    [ValidatePattern('^[\w.:-]+$')] [string]$Serial = '127.0.0.1:16384',
    [string]$AdbPath = 'adb'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$launcher = Join-Path $PSScriptRoot 'Invoke-AutoX.ps1'
$data = Join-Path $PSScriptRoot $(if ($Backfill) { 'data/backfill' } else { 'data' })
$stopFile = Join-Path $data 'watch-stop.flag'
$log = Join-Path $data 'full-run-progress.log'
$adbArguments = @{Serial = $Serial; AdbPath = $AdbPath; Backfill = $Backfill.IsPresent; CatalogPath = $CatalogPath}
$allChapters = @(& $launcher List -Section 全部 @adbArguments)
$ordered = [System.Collections.Generic.List[object]]::new()
$seenIds = @{}
foreach ($section in $SectionOrder) {
    foreach ($chapter in ($allChapters | Where-Object section -EQ $section)) {
        if (!$seenIds.ContainsKey([string]$chapter.id)) {
            $seenIds[[string]$chapter.id] = $true
            $ordered.Add($chapter)
        }
    }
}
foreach ($chapter in $allChapters) {
    if (!$seenIds.ContainsKey([string]$chapter.id)) {
        $seenIds[[string]$chapter.id] = $true
        $ordered.Add($chapter)
    }
}
$chapters = @($ordered.ToArray())
$chapterById = @{}
foreach ($chapter in $chapters) { $chapterById[[string]$chapter.id] = $chapter }
$exported = @{}
$recoveredCrashes = @{}
$recoveredPrompts = @{}
$retriedLoads = @{}

function Write-ProgressLine([string]$Message) {
    $line = '{0:o} {1}' -f (Get-Date), $Message
    Add-Content -LiteralPath $log -Value $line -Encoding utf8
    Write-Output $line
}

function Get-KnownCrash($Status) {
    if ($Status.state -ne 'blocked' -or $Status.detail -notmatch '未核对到目标章节及题号|医考帮已离开前台|主翻页控件未推进|目录缺少|未进入目标章节答题卡|Question list is missing') {
        return $null
    }
    $lines = & $AdbPath -s $Serial logcat -d -v epoch -s 'yikaobang.yixu:F'
    if ($LASTEXITCODE -ne 0) { return $null }
    $last = $lines | Select-String -SimpleMatch 'JNI ERROR (app bug): weak global reference table overflow' | Select-Object -Last 1
    if (!$last -or $last.Line -notmatch '^\s*(\d+)\.\d+\s+(\d+)\s+') { return $null }
    $epoch = [long]$Matches[1]
    $appProcess = $Matches[2]
    $crashTime = [DateTimeOffset]::FromUnixTimeSeconds($epoch)
    $statusTime = [DateTimeOffset]$Status.updated_at
    $ageSeconds = ($statusTime - $crashTime).TotalSeconds
    if ($ageSeconds -lt -2 -or $ageSeconds -gt 45) { return $null }
    return "$epoch/$appProcess"
}

function Close-KnownHomePrompts($Status) {
    if ($Status.state -ne 'blocked' -or $Status.detail -notmatch 'ForceUpdateActivity|android\.app\.Dialog|android\.widget\.FrameLayout|目录缺少栏目|题库首页被其他窗口遮挡') {
        return $false
    }
    $window = '/sdcard/ykb-export-watch-window.xml'
    $dismissed = @{}
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        if (Test-Path -LiteralPath $stopFile -PathType Leaf) { return $false }
        $dump = & $AdbPath -s $Serial shell uiautomator dump $window
        if ($LASTEXITCODE -ne 0 -or ($dump -join '') -notmatch 'dumped to:') { break }
        [xml]$layout = (& $AdbPath -s $Serial shell cat $window) -join ''
        if ($LASTEXITCODE -ne 0) { break }
        $node = $layout.SelectSingleNode('//node[@resource-id="com.yikaobang.yixue:id/umeng_update_id_cancel" and @text="下次再说"]')
        $kind = 'optional update'
        if (!$node) {
            $banner = $layout.SelectSingleNode('//node[@resource-id="com.yikaobang.yixue:id/banner" and @class="android.widget.FrameLayout"]')
            if (!$banner) { break }
            $node = $layout.SelectSingleNode('//node[@resource-id="com.yikaobang.yixue:id/close" and @class="android.widget.ImageView" and @clickable="true"]')
            $kind = 'home promotion'
        }
        if (!$node -or $dismissed.ContainsKey($kind) -or $node.bounds -notmatch '\[(\d+),(\d+)\]\[(\d+),(\d+)\]') { break }
        $x = [int](([int]$Matches[1] + [int]$Matches[3]) / 2)
        $y = [int](([int]$Matches[2] + [int]$Matches[4]) / 2)
        & $AdbPath -s $Serial shell input tap $x $y | Out-Null
        if ($LASTEXITCODE -ne 0) { break }
        $dismissed[$kind] = $true
        Start-Sleep -Seconds 2
    }
    return $dismissed.Count -gt 0
}

function Save-Checkpoint([string]$Id, [int]$Expected) {
    if (!$chapterById.ContainsKey($Id) -or $Expected -lt 1 -or
        ($exported.ContainsKey($Id) -and $exported[$Id] -ge $Expected)) { return }
    $result = & $launcher Pull -ChapterId $Id @adbArguments
    if ($result.Saved -lt $Expected -or $result.Total -ne $chapterById[$Id].count) {
        throw "章节导出数量与断点不符 $Id"
    }
    $exported[$Id] = $result.Saved
    Write-ProgressLine ("Export {0} {1} {2}/{3}" -f $Id, $result.Chapter, $result.Saved, $result.Total)
}

function Save-FinalExports {
    foreach ($chapter in $chapters) {
        Save-Checkpoint $chapter.id $chapter.count
    }
    if ($Backfill) {
        $verification = & (Join-Path $PSScriptRoot 'Test-Backfill.ps1') -CatalogPath $CatalogPath
        Write-ProgressLine ("Verified " + ($verification | ConvertTo-Json -Compress -Depth 6))
    }
    Write-ProgressLine ("Complete {0} chapters, {1} card positions" -f $chapters.Count, (($chapters | Measure-Object count -Sum).Sum))
}

function Start-AllChapters([string[]]$Ids) {
    & $launcher Start -ChapterId $Ids -MaxSlots 0 -MaxMinutes 1440 -IfNotPaused @adbArguments
}

function Stop-KnownAppHang {
    if (Test-Path -LiteralPath $stopFile) { return $false }
    & $AdbPath -s $Serial shell am force-stop com.yikaobang.yixue | Out-Null
    if ($LASTEXITCODE -ne 0) { throw '未能重新打开卡在加载中的医考帮' }
    Start-Sleep -Seconds 3
    return $true
}

New-Item -ItemType Directory -Path $data -Force | Out-Null
$watchLock = [IO.File]::Open((Join-Path $data 'watch.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
$manageAccess = $false
try {
    if ($Resume -and (Test-Path -LiteralPath $stopFile -PathType Leaf)) {
        Remove-Item -LiteralPath $stopFile
    }
    if ($Start -and $Backfill -and !(Test-Path -LiteralPath $stopFile)) {
        $manageAccess = $true
        & $launcher Enable @adbArguments | Out-Null
    }
    $status = if ($Start) { Start-AllChapters @($chapters.id) } else { & $launcher Status @adbArguments }
    if (!$status) { throw '请先启动全库采集' }
    $run = $status.run_id
    $plan = Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $data 'ykb-export-batch.json') | ConvertFrom-Json -Depth 12
    $planIds = @($plan.chapters.id)
    if ($plan.runId -ne $run -or $planIds.Count -ne $chapters.Count -or
        @($planIds | Sort-Object -Unique).Count -ne $chapters.Count -or
        @($planIds | Where-Object { !$chapterById.ContainsKey([string]$_) }).Count) {
        throw '当前运行配置与全库监看范围不符'
    }
    $previous = ''
    $progressAt = Get-Date
    $lastReport = (Get-Date).AddMinutes(-5)
    $readFailures = 0
    Write-ProgressLine "Watch run $run"

    while ($true) {
        if (Test-Path -LiteralPath $stopFile -PathType Leaf) {
            if ($status.state -in 'running', 'cooldown') { & $launcher Pause @adbArguments }
            for ($attempt = 0; $attempt -lt 12 -and $status.state -in 'running', 'cooldown'; $attempt++) {
                Start-Sleep -Seconds 1
                $status = & $launcher Status @adbArguments
            }
            if ($status.chapter_id -and $status.next_number -gt 1) {
                Save-Checkpoint $status.chapter_id ($status.next_number - 1)
            }
            Write-ProgressLine "Manual stop, next $($status.next_number)"
            $status
            break
        }

        try {
            $status = & $launcher Status @adbArguments
            $readFailures = 0
        } catch {
            $readFailures++
            Write-ProgressLine "Status read failed ($readFailures): $_"
            if ($readFailures -ge 5) { throw }
            Start-Sleep -Seconds 12
            continue
        }
        if (!$status -or $status.run_id -ne $run) {
            Write-ProgressLine 'Run changed or status missing'
            break
        }

        $id = [string]$status.chapter_id
        $phase = [string]$status.state
        $key = "$id/$phase/$($status.next_number)"
        if ($key -ne $previous) { $progressAt = Get-Date; $previous = $key }
        if ($phase -notin 'running', 'cooldown' -or ((Get-Date) - $lastReport).TotalSeconds -ge 115) {
            Write-ProgressLine ("{0} {1} next={2} new={3} {4}" -f $phase, $status.chapter, $status.next_number, $status.saved_this_run, $status.detail)
            $lastReport = Get-Date
        }
        if ($chapterById.ContainsKey($id) -and $status.next_number -eq ($chapterById[$id].count + 1)) {
            Save-Checkpoint $id $chapterById[$id].count
        }
        if ($phase -eq 'complete') {
            Save-FinalExports
            $status
            break
        }
        if ($phase -notin 'running', 'cooldown' -or ((Get-Date) - $progressAt).TotalSeconds -gt 240) {
            if ($id -and $status.next_number -gt 1) { Save-Checkpoint $id ($status.next_number - 1) }
            $crash = Get-KnownCrash $status
            $restart = $false
            if ($crash -and !$recoveredCrashes.ContainsKey($crash) -and !(Test-Path -LiteralPath $stopFile -PathType Leaf)) {
                $recoveredCrashes[$crash] = $true
                Write-ProgressLine "Confirmed app crash $crash, reopening from checkpoint"
                $restart = !$Backfill -or (Stop-KnownAppHang)
            } else {
                $promptKey = "$id/$($status.next_number)"
                if (!$recoveredPrompts.ContainsKey($promptKey) -and (Close-KnownHomePrompts $status)) {
                    $recoveredPrompts[$promptKey] = $true
                    Write-ProgressLine "Closed known home prompt at $promptKey, reopening from checkpoint"
                    $restart = $true
                }
                if ($Backfill -and !$restart -and $phase -eq 'blocked' -and
                    $status.detail -match '未进入目标章节答题卡|未返回目标答题卡|题页统计未加载') {
                    if (!$retriedLoads.ContainsKey($promptKey)) { $retriedLoads[$promptKey] = 0 }
                    if ($retriedLoads[$promptKey] -lt 2 -and (Stop-KnownAppHang)) {
                        $retriedLoads[$promptKey]++
                        Write-ProgressLine "Reload $promptKey, retry $($retriedLoads[$promptKey])/2"
                        $restart = $true
                    }
                }
            }
            if ($restart -and !(Test-Path -LiteralPath $stopFile -PathType Leaf)) {
                $status = Start-AllChapters $planIds
                $run = $status.run_id
                $progressAt = Get-Date
                continue
            }
            $status
            break
        }
        Start-Sleep -Seconds 12
    }
} finally {
    try {
        if ($manageAccess) {
            $access = @(& $launcher Disable @adbArguments)
            Write-ProgressLine ("AutoX access restored " + ($access -join ' / '))
        }
    } finally {
        $watchLock.Dispose()
    }
}
