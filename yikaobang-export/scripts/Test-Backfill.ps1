#Requires -Version 7.0
[CmdletBinding()]
param(
    [switch]$Partial,
    [switch]$PublishStatistics,
    [string]$CatalogPath = (Join-Path (Split-Path $PSScriptRoot) 'chapters.json')
)

$ErrorActionPreference = 'Stop'
$data = Join-Path $PSScriptRoot 'data'
$backfill = Join-Path $data 'backfill'
$catalog = @(& (Join-Path $PSScriptRoot 'Invoke-AutoX.ps1') List -Section 全部 -CatalogPath $CatalogPath)
$summary = [ordered]@{
    Chapters = 0; Positions = 0; StatisticsAdded = 0; Statistics = 0
    DifficultyStars = 0; MissingDifficulty = @(); Updated = 0; Tags = 0; Corrections = 0
}
$immutableFields = @('stem', 'options', 'answer', 'answer_keys', 'explanation', 'original_number', 'tab')
$missingStars = [System.Collections.Generic.List[string]]::new()

foreach ($chapter in $catalog) {
    $id = $chapter.id
    $original = Join-Path $data "chapters/$id.jsonl"
    $enhanced = Join-Path $backfill "chapters/$id.jsonl"
    if (($Partial -or $PublishStatistics) -and !(Test-Path -LiteralPath $enhanced)) { continue }
    $old = [IO.File]::ReadLines($original).GetEnumerator()
    $expected = 1
    try {
        foreach ($line in [IO.File]::ReadLines($enhanced)) {
            if (!$old.MoveNext()) { throw "补采记录多于原始记录 $id/$expected" }
            $source = ConvertFrom-Json -InputObject $old.Current -Depth 32
            $row = ConvertFrom-Json -InputObject $line -Depth 32
            if ($row.number -ne $expected -or $source.number -ne $expected -or $row.chapter -cne $chapter.title -or
                $row.displayed_total -ne $chapter.count -or $row.shared_stem -cne $source.shared_stem) {
                throw "题号、章节或共同题干不匹配 $id/$expected"
            }
            $parts = if ($row.sub_questions) { @($row.sub_questions) } else { @($row.question) }
            $olderParts = if ($source.sub_questions) { @($source.sub_questions) } else { @($source.question) }
            if ($parts.Count -ne $olderParts.Count) { throw "病例记录形状改变 $id/$expected" }
            for ($j = 0; $j -lt $parts.Count; $j++) {
                $item = $parts[$j]
                $older = $olderParts[$j]
                foreach ($field in $immutableFields) {
                    if ((ConvertTo-Json -InputObject $item.$field -Depth 8 -Compress) -cne
                        (ConvertTo-Json -InputObject $older.$field -Depth 8 -Compress)) {
                        throw "原有字段改变 $id/$expected/$field"
                    }
                }
                $stat = $item.statistics
                if (!$stat.text -or $null -eq $stat.all_attempts -or $null -eq $stat.all_correct -or
                    $null -eq $stat.all_accuracy_percent -or $stat.all_accuracy_percent -lt 0 -or
                    $stat.all_accuracy_percent -gt 100 -or $stat.all_correct -gt $stat.all_attempts) {
                    throw "缺少有效统计 $id/$expected"
                }
                if ($null -eq $older.statistics.all_accuracy_percent) { $summary.StatisticsAdded++ }
                $summary.Statistics++
                $summary.Positions++
                if ($item.PSObject.Properties['difficulty_stars'] -and $item.difficulty_stars -is [long] -and
                    $item.difficulty_stars -ge 0 -and $item.difficulty_stars -le 5) {
                    $summary.DifficultyStars++
                } else {
                    $missingStars.Add("$id/$expected")
                }
                if ($item.updated) { $summary.Updated++ }
                if ($item.tags) { $summary.Tags++ }
                if ($null -ne $item.correction_count) { $summary.Corrections++ }
                $expected++
            }
        }
        if ($expected -eq $chapter.count + 1 -and !$old.MoveNext()) { $summary.Chapters++ }
        elseif (!$Partial -and !$PublishStatistics) { throw "补采章节未完成 $id/$expected" }
    } finally {
        $old.Dispose()
    }
}
$summary.MissingDifficulty = @($missingStars.ToArray())
if ($PublishStatistics) {
    $published = Join-Path $backfill 'statistics-complete'
    if (Test-Path -LiteralPath $published) { throw "全站统计成品目录已存在 $published" }
    $staging = Join-Path $backfill "statistics-complete-$([guid]::NewGuid().ToString('N')).tmp"
    [void][IO.Directory]::CreateDirectory($staging)
    $publishedPositions = 0
    $publishedStars = 0
    foreach ($chapter in $catalog) {
        $name = "$($chapter.id).jsonl"
        $lines = [IO.File]::ReadAllLines((Join-Path $data "chapters/$name"))
        $enhanced = Join-Path $backfill "chapters/$name"
        if (Test-Path -LiteralPath $enhanced) {
            $supplement = [IO.File]::ReadAllLines($enhanced)
            [Array]::Copy($supplement, $lines, $supplement.Length)
        }
        $expected = 1
        foreach ($line in $lines) {
            $row = ConvertFrom-Json -InputObject $line -Depth 32
            if ($row.number -ne $expected -or $row.chapter -cne $chapter.title -or $row.displayed_total -ne $chapter.count) {
                throw "成品题号或章节不匹配 $($chapter.id)/$expected"
            }
            $parts = if ($row.sub_questions) { @($row.sub_questions) } else { @($row.question) }
            foreach ($item in $parts) {
                $stats = $item.statistics
                if (!$stats.text -or $null -eq $stats.all_attempts -or $null -eq $stats.all_correct -or
                    $null -eq $stats.all_accuracy_percent -or $null -eq $stats.favorite_count) {
                    throw "成品仍缺全站统计 $($chapter.id)/$expected"
                }
                if ($null -ne $item.difficulty_stars) { $publishedStars++ }
                $expected++
                $publishedPositions++
            }
        }
        if ($expected -ne $chapter.count + 1) { throw "成品题量不匹配 $($chapter.id)" }
        [IO.File]::WriteAllLines((Join-Path $staging $name), $lines, [Text.UTF8Encoding]::new($false))
    }
    [IO.Directory]::Move($staging, $published)
    $summary.PublishedDirectory = $published
    $summary.PublishedChapters = $catalog.Count
    $summary.PublishedPositions = $publishedPositions
    $summary.PublishedStars = $publishedStars
}
[pscustomobject]$summary
