// Read the five star centers from the foreground question. Screens stay in memory.
function visibleDifficultyStars(snapshot) {
    var labels = get(snapshot, "difficulty").filter(function (node) { return /^难度\s*[：:]/.test(node.text); });
    var container = get(snapshot, "difficultyContainer")[0];
    var list = get(snapshot, "list")[0];
    if (labels.length !== 1 || !container || !list) return null;
    var label = labels[0];
    if (label.y < Math.max(list.top, container.top) + 5 || label.y > Math.min(list.bottom, container.bottom) - 5) return null;
    var shot = captureScreen();
    if (!shot || shot.getWidth() !== device.width || shot.getHeight() !== device.height) return null;
    var scale = (label.bottom - label.top) / 32;
    if (scale < 0.65 || scale > 1.6) return null;
    var count = 0;
    var sawGray = false;
    for (var i = 0; i < 5; i++) {
        var x = Math.round(label.right + (14 + i * 42) * scale);
        var pixel = images.pixel(shot, x, label.y);
        var r = colors.red(pixel);
        var g = colors.green(pixel);
        var b = colors.blue(pixel);
        var gold = Math.abs(r - 255) < 10 && Math.abs(g - 193) < 12 && b < 15;
        var gray = Math.abs(r - 223) < 12 && Math.abs(g - 228) < 12 && Math.abs(b - 235) < 12;
        if ((!gold && !gray) || (gold && sawGray)) return null;
        if (gold) count++;
        else sawGray = true;
    }
    return count;
}

function needsVisibleFooter(existing, item, snapshot) {
    if (existing.updated || item.updated || !item.explanation) return false;
    var footerReached = Object.keys(snapshot).some(function (id) {
        return snapshot[id].some(function (node) { return /^(最热评论|最新评论|加载完成|暂无评论)/.test(node.text); });
    });
    return !footerReached;
}

function normalizedText(text) {
    return String(text || "").replace(/\s/g, "");
}

function mergeVisibleFields(existing, live, chapter, number) {
    var liveOptions = live.options.map(function (item) { return normalizedText(item.text); });
    var oldOptions = existing.options.map(function (item) { return normalizedText(item.text); });
    if (normalizedText(existing.stem) !== normalizedText(live.stem) ||
        JSON.stringify(existing.answer_keys) !== JSON.stringify(live.answer_keys) ||
        JSON.stringify(oldOptions) !== JSON.stringify(liveOptions)) {
        throw new Error("题干、选项或答案与原始记录不一致 " + chapter.title + " #" + number);
    }
    ["source", "outline", "point", "updated", "difficulty"].forEach(function (field) {
        if (!existing[field]) existing[field] = live[field] || null;
    });
    if (!existing.statistics || existing.statistics.all_accuracy_percent == null) existing.statistics = live.statistics;
    if (!existing.statistics || existing.statistics.all_accuracy_percent == null ||
        existing.statistics.all_attempts == null || existing.statistics.all_correct == null) {
        throw new Error("题页统计未加载 " + chapter.title + " #" + number);
    }
    existing.tags = existing.tags && existing.tags.length ? existing.tags : live.tags;
    existing.difficulty_stars = live.difficulty_stars == null ? null : live.difficulty_stars;
    existing.correction_count = live.correction_count == null ? null : live.correction_count;
}

function backfillRow(chapter, number, start, originalBase) {
    var path = rowPath(originalBase + "/chapters/" + chapter.id, number);
    if (!files.exists(path)) throw new Error("缺少原始断点记录 " + chapter.title + " #" + number);
    var row = JSON.parse(files.read(path));
    if (row.number !== number || row.chapter !== chapter.title || row.displayed_total !== chapter.count) {
        throw new Error("原始记录与当前题卡不一致 " + chapter.title + " #" + number);
    }
    var related = !!get(start, "tabs").length;
    var parts = row.sub_questions || [row.question];
    var snapshot = start;
    for (var i = 0; i < parts.length; i++) {
        if (related) {
            snapshot = showCaseHeader(snapshot);
            if (i) {
                var tab = get(snapshot, "tabs").filter(function (node) { return node.text === parts[i].tab; })[0];
                tapPaced(tab);
                sleep(650);
                snapshot = showCaseHeader(screen());
            }
            var stems = sorted(get(snapshot, "stem"), "y");
            var current = identity(snapshot);
            if (!current || current.number !== number + i || current.total !== chapter.count ||
                stems.length !== 2 || normalizedText(stems[0].text) !== normalizedText(row.shared_stem)) {
                throw new Error("病例编号或共用题干与原始记录不一致 " + chapter.title + " #" + (number + i));
            }
        }
        var read = readPart(snapshot, related, parts[i]);
        mergeVisibleFields(parts[i], read.item, chapter, number + i);
        snapshot = read.end;
    }
    return { question: row, relatedTabs: related && parts.length === 1 };
}
