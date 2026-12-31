// The PowerShell launcher bundles this file with navigation.js and question.js.
var pkg = "com.yikaobang.yixue";
var outputRoot = context.getExternalFilesDir(null).getAbsolutePath();
var originalBase = outputRoot + "/ykb-export-batch";
var config = JSON.parse(files.read("/sdcard/Download/ykb-export-batch.json"));
var base = config.backfill ? outputRoot + "/ykb-export-backfill" : originalBase;
if (!/^[a-f0-9]{32}$/.test(config.runId) || !Array.isArray(config.chapters) || !config.chapters.length ||
    !config.chapters.every(function (chapter) {
        return /^\d{5,10}$/.test(chapter.id) && typeof chapter.title === "string" &&
            Number.isInteger(chapter.count) && chapter.count > 0;
    }) || !Number.isInteger(config.intervalMs) || config.intervalMs < 2000 ||
    !Number.isInteger(config.maxMinutes) || config.maxMinutes < 1 ||
    !Number.isInteger(config.maxSlots) || config.maxSlots < 0 ||
    !Number.isInteger(config.chapterPauseSeconds) || config.chapterPauseSeconds < 30) {
    throw new Error("采集配置无效，请使用 PowerShell 启动脚本生成配置");
}
var statusFile = base + "/status.json";
var pauseFile = base + "/pause-" + config.runId;
var nextActionAt = 0;
var deadline = monotonicNow() + config.maxMinutes * 60000;
var currentChapter = null;
var nextNumber = null;
var savedThisRun = 0;
var appVersion = String(context.getPackageManager().getPackageInfo(pkg, 0).versionName);

function persist(path, value) {
    var destination = new java.io.File(path);
    var temporary = new java.io.File(path + ".tmp");
    var stream = new java.io.FileOutputStream(temporary);
    try {
        stream.write(new java.lang.String(JSON.stringify(value) + "\n").getBytes("UTF-8"));
        stream.getFD().sync();
    } finally {
        stream.close();
    }
    if (!temporary.renameTo(destination)) throw new Error("保存失败 " + destination.getName());
}

function report(state, detail) {
    var status = {
        run_id: config.runId, state: state, detail: detail || null,
        chapter_id: currentChapter && currentChapter.id,
        chapter: currentChapter && currentChapter.title,
        next_number: nextNumber, saved_this_run: savedThisRun,
        updated_at: new Date().toISOString()
    };
    persist(statusFile, status);
    if (state !== "running") android.util.Log.i("YkbExportBatch", state + " " + (detail || ""));
}

function checkStop() {
    var reason = files.exists(pauseFile) ? "收到暂停请求" : (monotonicNow() >= deadline ? "达到本轮时间上限" : null);
    if (reason) {
        var error = new Error(reason);
        error.isPause = true;
        throw error;
    }
}

function monotonicNow() {
    return Number(android.os.SystemClock.elapsedRealtime());
}

function waitUntil(time) {
    var remaining = time - monotonicNow();
    while (remaining > 0) {
        checkStop();
        sleep(Math.min(500, remaining));
        remaining = time - monotonicNow();
    }
    checkStop();
}

function paced(action) {
    waitUntil(nextActionAt);
    if (currentPackage() !== pkg) throw new Error("医考帮已离开前台");
    try {
        return action();
    } finally {
        nextActionAt = monotonicNow() + config.intervalMs;
    }
}

function rowPath(folder, number) {
    return folder + "/" + ("0000" + number).slice(-5) + ".json";
}

function checkpoint(chapter, folder) {
    var metaPath = folder + "/chapter.json";
    var meta = {
        schema: 1, id: chapter.id, title: chapter.title, section: chapter.section,
        category: chapter.category, count: chapter.count, app_version: appVersion
    };
    files.ensureDir(folder + "/");
    var records = files.listDir(folder, function (name) { return /^\d{5}\.json$/.test(name); }).sort();
    if (!files.exists(metaPath)) {
        if (records.length) throw new Error("章节记录存在但缺少章节元数据 " + chapter.id);
        persist(metaPath, meta);
    }
    if (JSON.stringify(JSON.parse(files.read(metaPath))) !== JSON.stringify(meta)) {
        throw new Error("章节目录或医考帮版本与此前记录不一致 " + chapter.id);
    }
    var expected = 1;
    records.forEach(function (name) {
        if (folder + "/" + name !== rowPath(folder, expected)) throw new Error("已落盘的题号有断档 " + chapter.id);
        var row = JSON.parse(files.read(folder + "/" + name));
        if (row.number !== expected || row.chapter !== chapter.title || row.displayed_total !== chapter.count) {
            throw new Error("已落盘记录与章节不符 " + chapter.id + " / " + name);
        }
        if (row.sub_questions) {
            row.sub_questions.forEach(function (part, index) {
                if (part.original_number !== expected + index) throw new Error("已落盘病例子题编号不连续 " + name);
            });
        }
        var slots = row.sub_questions ? row.sub_questions.length : 1;
        if (!slots || expected + slots - 1 > chapter.count) throw new Error("已落盘题号超出章节范围");
        expected += slots;
    });
    return expected;
}

function collectChapter(chapter) {
    var folder = base + "/chapters/" + chapter.id;
    nextNumber = checkpoint(chapter, folder);
    if (nextNumber > chapter.count) return false;
    report("running", "打开章节");
    chooseUnfilteredRecite(openChapter(chapter));
    openCard(nextNumber);

    while (nextNumber <= chapter.count) {
        var snapshot = questionAt(chapter, nextNumber, true);
        var read = config.backfill ? backfillRow(chapter, nextNumber, snapshot, originalBase) : readQuestion(snapshot, identity(snapshot));
        var row = read.question;
        var parts = row.sub_questions;
        var slots = parts ? parts.length : 1;
        var following = nextNumber + slots;
        if (following > chapter.count + 1) throw new Error("病例编号超出章节范围");
        if (parts) {
            // Verify the next main page before assigning consecutive card numbers to the case.
            if (following <= chapter.count) {
                advanceQuestion();
                questionAt(chapter, following, config.backfill);
            }
            parts.forEach(function (part, index) { part.original_number = nextNumber + index; });
        }
        var path = rowPath(folder, nextNumber);
        if (files.exists(path)) throw new Error("记录已存在 " + path);
        persist(path, row);
        nextNumber = following;
        savedThisRun += slots;
        report("running", null);
        if (config.maxSlots && savedThisRun >= config.maxSlots) return true;
        if (nextNumber > chapter.count) return true;
        if (read.relatedTabs) {
            reopenCard(chapter, nextNumber);
        } else if (!parts) {
            advanceQuestion();
        }
    }
}

function run() {
    if (config.captureStars) {
        report("running", "等待安卓屏幕捕获许可");
        if (!requestScreenCapture(false)) throw new Error("屏幕捕获授权未获得");
    }
    report("running", "等待无障碍与医考帮前台");
    sleep(2000);
    auto.waitFor();
    var foregroundDeadline = monotonicNow() + 20000;
    while ((currentPackage() !== pkg || activityIs("WelcomeActivity") ||
        (config.backfill && activityIs("FrameLayout"))) && monotonicNow() < foregroundDeadline) {
        checkStop();
        sleep(250);
    }
    if (currentPackage() !== pkg) throw new Error("医考帮未进入前台");
    for (var i = 0; i < config.chapters.length; i++) {
        checkStop();
        currentChapter = config.chapters[i];
        var captured = collectChapter(currentChapter);
        var lastChapterFinished = i + 1 === config.chapters.length && nextNumber > currentChapter.count;
        if (config.maxSlots && savedThisRun >= config.maxSlots && !lastChapterFinished) {
            report("paused", "达到本轮题量上限");
            return;
        }
        if (captured && i + 1 < config.chapters.length) {
            report("cooldown", "章节间休息");
            waitUntil(monotonicNow() + config.chapterPauseSeconds * 1000);
        }
    }
    report("complete", "所选章节已全部采集");
}

files.ensureDir(base + "/");
files.ensureDir(originalBase + "/");
var lockFile = new java.io.RandomAccessFile(originalBase + "/runner.lock", "rw");
var lock;
try {
    lock = lockFile.getChannel().tryLock();
    if (!lock) throw new Error("已有采集进程在运行");
    run();
} catch (error) {
    if (lock) report(error.isPause ? "paused" : "blocked", String(error));
    else android.util.Log.e("YkbExportBatch", String(error));
} finally {
    if (lock) lock.release();
    lockFile.close();
}
