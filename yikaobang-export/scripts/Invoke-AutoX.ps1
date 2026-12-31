#Requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory, Position = 0)]
    [ValidateSet('List', 'Enable', 'Disable', 'Start', 'Status', 'Pause', 'Pull')]
    [string]$Action,
    [string[]]$ChapterId,
    [string]$Section = '全部',
    [string]$CatalogPath = (Join-Path (Split-Path $PSScriptRoot) 'chapters.json'),
    [string[]]$SectionNames = @('公共理论', '专业理论', '基本技能'),
    [ValidateRange(2, 300)] [int]$IntervalSeconds = 2,
    [ValidateRange(0, 6500)] [int]$MaxSlots = 120,
    [ValidateRange(1, 1440)] [int]$MaxMinutes = 45,
    [switch]$Recover,
    [switch]$Backfill,
    [switch]$WithoutStars,
    [switch]$IfNotPaused,
    [ValidatePattern('^[\w.:-]+$')] [string]$Serial = '127.0.0.1:16384',
    [string]$AdbPath = 'adb'
)

$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$AutoX = 'org.autojs.autoxjs.v7'
$Service = "$AutoX/com.stardust.autojs.core.accessibility.AccessibilityService"
$trackName = if ($Backfill) { 'ykb-export-backfill' } else { 'ykb-export-batch' }
$RemoteRoot = "/sdcard/Android/data/$AutoX/files/$trackName"
$RemoteScript = '/sdcard/Download/ykb-export-batch.js'
$RemoteConfig = '/sdcard/Download/ykb-export-batch.json'
$Data = Join-Path $PSScriptRoot $(if ($Backfill) { 'data/backfill' } else { 'data' })
$stopFile = Join-Path $Data 'watch-stop.flag'

function Invoke-Adb {
    $result = & $AdbPath -s $Serial @args
    if ($LASTEXITCODE -ne 0) { throw "ADB command failed: $($args -join ' ')" }
    $result
}

function Get-Status {
    & $AdbPath -s $Serial shell test -f "$RemoteRoot/status.json"
    if ($LASTEXITCODE -ne 0) { return $null }
    (Invoke-Adb shell cat "$RemoteRoot/status.json") -join "`n" | ConvertFrom-Json
}

function Get-Chapters {
    if (!(Test-Path -LiteralPath $CatalogPath -PathType Leaf)) {
        throw "未找到章节目录文件：$CatalogPath（请参照 chapters.example.json 准备你的科目目录，或通过 -CatalogPath 指定路径）"
    }
    $groups = Get-Content -Raw -Encoding utf8 -LiteralPath $CatalogPath | ConvertFrom-Json -NoEnumerate -Depth 50
    for ($index = 0; $index -lt $groups.Count; $index++) {
        $sectionName = if ($index -lt $SectionNames.Count) { $SectionNames[$index] } else { "栏目$($index + 1)" }
        foreach ($category in $groups[$index]) {
            $resolvedSection = if ($category.PSObject.Properties['section'] -and $category.section) { [string]$category.section } else { $sectionName }
            foreach ($entry in $category.children) {
                [ordered]@{
                    id = [string]$entry.chapter_id; section = $resolvedSection
                    category = [string]$category.title; title = [string]$entry.title
                    firstTitle = [string]$category.children[0].title; count = [int]$entry.count
                }
            }
        }
    }
}

function Set-Access([bool]$Enabled) {
    $old = ((Invoke-Adb shell settings get secure enabled_accessibility_services) -join '').Trim()
    $services = @($old -split ':' | Where-Object { $_ -and $_ -ne 'null' -and $_ -ne $Service })
    if ($Enabled) {
        $services += $Service
        Invoke-Adb shell cmd appops set --uid $AutoX MANAGE_EXTERNAL_STORAGE allow
    } else {
        Invoke-Adb shell cmd appops set $AutoX MANAGE_EXTERNAL_STORAGE default
        Invoke-Adb shell cmd appops set --uid $AutoX MANAGE_EXTERNAL_STORAGE default
    }
    if ($services.Count) {
        Invoke-Adb shell settings put secure enabled_accessibility_services ($services -join ':')
        Invoke-Adb shell settings put secure accessibility_enabled 1
    } else {
        Invoke-Adb shell settings delete secure enabled_accessibility_services
        Invoke-Adb shell settings put secure accessibility_enabled 0
    }
    Invoke-Adb shell settings get secure enabled_accessibility_services
    Invoke-Adb shell cmd appops get $AutoX MANAGE_EXTERNAL_STORAGE
}

function Export-Chapter([string]$Id) {
    $raw = Join-Path $Data 'raw'
    $destination = Join-Path $Data 'chapters'
    $folder = Join-Path $raw $Id
    # Pull to a clean staging folder so obsolete local rows cannot mask a missing remote row.
    $stage = Join-Path $Data "pull-$Id-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path $raw,$destination,$stage -Force | Out-Null
    Invoke-Adb pull "$RemoteRoot/chapters/$Id/." $stage | Out-Null
    $meta = Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $stage 'chapter.json') | ConvertFrom-Json
    if ($meta.id -ne $Id) { throw "Unexpected chapter ID $($meta.id)" }
    $sourceRows = @(Get-ChildItem -LiteralPath $stage -File | Where-Object Name -Match '^\d{5}\.json$' | Sort-Object Name)
    $expected = 1
    $json = foreach ($sourceRow in $sourceRows) {
        $text = (Get-Content -Raw -Encoding utf8 -LiteralPath $sourceRow.FullName).Trim()
        $row = $text | ConvertFrom-Json -Depth 40
        if ($sourceRow.Name -ne ('{0:D5}.json' -f $expected) -or $row.number -ne $expected -or
            $row.chapter -ne $meta.title -or $row.displayed_total -ne $meta.count) {
            throw "Unexpected chapter or number in $($sourceRow.FullName)"
        }
        $slots = if ($row.sub_questions) { @($row.sub_questions) } else { @($row.question) }
        for ($i = 0; $i -lt $slots.Count; $i++) {
            $slot = $slots[$i]
            if (!$slot.stem -or !$slot.options -or !$slot.answer_keys -or !$slot.explanation -or
                ($row.sub_questions -and $slot.original_number -ne ($expected + $i))) {
                throw "Incomplete question in $($sourceRow.FullName)"
            }
        }
        $expected += $slots.Count
        if ($expected -gt $meta.count + 1) { throw "Question count exceeded in $Id" }
        $text
    }
    $output = Join-Path $destination "$Id.jsonl"
    $temp = Join-Path $stage 'export.tmp'
    [IO.File]::WriteAllLines($temp, [string[]]@($json | Where-Object { $_ }), [Text.UTF8Encoding]::new($false))
    [IO.File]::Move($temp, $output, $true)
    New-Item -Path $folder -ItemType Directory -Force | Out-Null
    foreach ($item in @($sourceRows) + @(Get-Item -LiteralPath (Join-Path $stage 'chapter.json'))) {
        [IO.File]::Move($item.FullName, (Join-Path $folder $item.Name), $true)
    }
    if (!(Get-ChildItem -LiteralPath $stage -Force | Select-Object -First 1)) {
        Remove-Item -LiteralPath $stage
    }
    [pscustomobject]@{ Id = $Id; Chapter = $meta.title; Saved = $expected - 1; Total = $meta.count; File = $output }
}

if ($Action -eq 'List') {
    Get-Chapters | Where-Object { $Section -eq '全部' -or $_.section -eq $Section } | ForEach-Object { [pscustomobject]$_ }
    return
}

if ($Action -eq 'Pause') {
    New-Item -ItemType Directory -Path $Data -Force | Out-Null
    [IO.File]::WriteAllText($stopFile, [DateTimeOffset]::UtcNow.ToString('o'))
}

$deviceState = & $AdbPath -s $Serial get-state 2>$null
if ($deviceState -ne 'device' -and $Serial -match '^[\w.-]+:\d+$') {
    & $AdbPath connect $Serial | Out-Null
}
Invoke-Adb get-state | Out-Null
switch ($Action) {
    'Enable' { Set-Access $true; return }
    'Disable' { Set-Access $false; return }
    'Status' { Get-Status; return }
    'Pause' {
        $status = Get-Status
        if (!$status -or $status.state -notin @('running', 'cooldown')) { Write-Output '当前没有正在运行的采集'; return }
        if ($status.run_id -notmatch '^[a-f0-9]{32}$') { throw 'Invalid run ID' }
        Invoke-Adb shell touch "$RemoteRoot/pause-$($status.run_id)"
        Write-Output '已发出暂停请求。用 Status 确认暂停后的下一个题号。'
        return
    }
    'Pull' {
        $ids = if ($ChapterId) { $ChapterId } else { @(Invoke-Adb shell ls "$RemoteRoot/chapters") }
        foreach ($id in $ids) {
            if ($id -notmatch '^\d+$') { throw "Invalid chapter ID $id" }
            Export-Chapter $id
        }
        return
    }
}

$catalog = @(Get-Chapters)
if ($IfNotPaused -and (Test-Path -LiteralPath $stopFile)) { throw '已收到暂停请求' }
$previous = Get-Status
if ($previous -and $previous.state -in @('running', 'cooldown') -and !$Recover) {
    throw '已有运行状态。请先用 Pause 暂停。若确认旧进程已退出，可用 Start -Recover 续跑。'
}
$selected = if ($ChapterId) {
    foreach ($id in ($ChapterId | Select-Object -Unique)) {
        $chapter = $catalog | Where-Object id -EQ $id
        if (!$chapter) { throw "Unknown chapter ID $id" }
        $chapter
    }
} else { $catalog | Where-Object { $Section -eq '全部' -or $_.section -eq $Section } }

$config = [ordered]@{
    runId = [guid]::NewGuid().ToString('N'); chapters = @($selected)
    intervalMs = $IntervalSeconds * 1000; maxSlots = $MaxSlots; maxMinutes = $MaxMinutes
    chapterPauseSeconds = 30; backfill = [bool]$Backfill; captureStars = ($Backfill -and !$WithoutStars)
}
New-Item -ItemType Directory -Path $Data -Force | Out-Null
$bundle = Join-Path $Data 'ykb-export-batch.js'
$configFile = Join-Path $Data 'ykb-export-batch.json'
$moduleNames = @('question.js','navigation.js')
if ($Backfill) { $moduleNames += 'backfill.js' }
$moduleNames += 'runner.js'
$modules = $moduleNames | ForEach-Object { Get-Content -Raw -Encoding utf8 -LiteralPath (Join-Path $PSScriptRoot $_) }
$modules -join "`n" | Set-Content -LiteralPath $bundle -Encoding utf8NoBOM
$config | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $configFile -Encoding utf8NoBOM
Invoke-Adb push $bundle $RemoteScript | Out-Null
Invoke-Adb push $configFile $RemoteConfig | Out-Null
Invoke-Adb shell am start -n "$AutoX/org.autojs.autojs.external.open.OpenIntentActivity" -d "file://$RemoteScript" | Out-Null
Start-Sleep -Milliseconds 750
$window = '/sdcard/ykb-export-launcher.xml'
Invoke-Adb shell uiautomator dump $window | Out-Null
[xml]$layout = (Invoke-Adb shell cat $window) -join ''
$confirm = $layout.SelectSingleNode('//node[@text="运行脚本" and @package="org.autojs.autoxjs.v7"]')
if (!$confirm -or $confirm.bounds -notmatch '\[(\d+),(\d+)\]\[(\d+),(\d+)\]') {
    throw '未定位到 AutoX.js 的运行确认按钮。请检查模拟器中的授权提示。'
}
$x = [int](([int]$Matches[1] + [int]$Matches[3]) / 2)
$y = [int](([int]$Matches[2] + [int]$Matches[4]) / 2)
Start-Sleep -Milliseconds 1300
if ($IfNotPaused -and (Test-Path -LiteralPath $stopFile)) { throw '已收到暂停请求' }
Invoke-Adb shell input tap $x $y
Start-Sleep -Milliseconds 600
if ($config.captureStars) {
    for ($attempt = 0; $attempt -lt 4; $attempt++) {
        $captureStatus = Get-Status
        if ($captureStatus.run_id -ne $config.runId) { Start-Sleep -Milliseconds 700; continue }
        if ($captureStatus.detail -ne '等待安卓屏幕捕获许可') { break }
        $dump = & $AdbPath -s $Serial shell uiautomator dump $window
        if ($LASTEXITCODE -ne 0 -or ($dump -join '') -notmatch 'dumped to:') { continue }
        [xml]$layout = (Invoke-Adb shell cat $window) -join ''
        $prompt = $layout.SelectSingleNode('//node[@package="com.android.systemui" and (@text="立即开始" or @text="Start now")]')
        if (!$prompt -or $prompt.bounds -notmatch '\[(\d+),(\d+)\]\[(\d+),(\d+)\]') { continue }
        if ($IfNotPaused -and (Test-Path -LiteralPath $stopFile)) { throw '已收到暂停请求' }
        $cx = [int](([int]$Matches[1] + [int]$Matches[3]) / 2)
        $cy = [int](([int]$Matches[2] + [int]$Matches[4]) / 2)
        Invoke-Adb shell input tap $cx $cy
        Start-Sleep -Seconds 2
        break
    }
    $captureStatus = Get-Status
    if ($captureStatus.run_id -eq $config.runId -and $captureStatus.detail -eq '等待安卓屏幕捕获许可') {
        throw 'AutoX.js 未获得可见星级所需的屏幕捕获授权'
    }
}
Invoke-Adb shell am start -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n 'com.yikaobang.yixue/com.psychiatrygarden.activity.WelcomeActivity' | Out-Null
for ($attempt = 0; $attempt -lt 14; $attempt++) {
    Start-Sleep -Milliseconds 750
    $status = Get-Status
    if ($status -and $status.run_id -eq $config.runId) { $status; return }
}
throw 'AutoX.js 未确认启动，请查看模拟器和 AutoX.js 日志。'
