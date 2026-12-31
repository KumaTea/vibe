function activityIs(name) {
    return String(currentActivity()).split(".").pop() === name;
}

function findText(snapshot, resource, label) {
    return (snapshot[resource] || []).filter(function (item) {
        return item.text.replace(/\s/g, "") === label.replace(/\s/g, "");
    })[0];
}

function waitScreen(predicate, message) {
    for (var attempt = 0; attempt < 20; attempt++) {
        var snapshot = screen();
        if (predicate(snapshot)) return snapshot;
        sleep(350);
    }
    throw new Error(message);
}

function tapPaced(node) {
    if (!node) throw new Error("缺少预期控件");
    var clicked = paced(function () {
        var matches = id(pkg + ":id/" + node.resource).text(node.text).find();
        for (var index = 0; index < matches.size(); index++) {
            var target = matches.get(index);
            var bounds = target.bounds();
            if (bounds.centerX() !== node.x || bounds.centerY() !== node.y) continue;
            for (var depth = 0; target && depth <= 5; depth++, target = target.parent()) {
                bounds = target.bounds();
                if (bounds.bottom - bounds.top > Math.max(150, 3 * (node.bottom - node.top))) break;
                if (target.clickable() && target.enabled() && target.click()) return true;
            }
        }
        return click(node.x, node.y);
    });
    if (!clicked) throw new Error("无法点击预期控件 " + node.text);
    sleep(480);
}

function swipeVertical(top, bottom, upwards) {
    checkStop();
    var x = Math.floor(device.width * 0.49);
    swipe(x, upwards ? top : bottom, x, upwards ? bottom : top, 475);
    sleep(560);
}

function scrollAccessible(resource, upwards) {
    checkStop();
    var matches = id(pkg + ":id/" + resource).find();
    for (var index = 0; index < matches.size(); index++) {
        var target = matches.get(index);
        var bounds = target.bounds();
        if (bounds.right <= bounds.left || bounds.bottom <= bounds.top || !target.scrollable()) continue;
        if (upwards ? target.scrollBackward() : target.scrollForward()) {
            sleep(560);
            return true;
        }
    }
    return false;
}

var handledHomePrompts = 0;

function directorySnapshot() {
    var snapshot = screen();
    var later = findText(snapshot, "umeng_update_id_cancel", "下次再说");
    if (later && findText(snapshot, "umeng_update_id_ok", "立即更新") && snapshot.tv_version_num) {
        tapPaced(later);
        handledHomePrompts++;
        snapshot = waitScreen(function (current) {
            return !current.umeng_update_frame && (current.banner || findText(current, "title", "题库"));
        }, "医考帮更新提示仍在显示");
    }
    if (snapshot.banner && snapshot.banner.some(function (item) { return item.className === "android.widget.FrameLayout"; }) &&
        snapshot.close && snapshot.close.length === 1 && snapshot.close[0].className === "android.widget.ImageView" &&
        !findText(snapshot, "title", "题库")) {
        tapPaced(snapshot.close[0]);
        handledHomePrompts++;
        return waitScreen(function (current) { return findText(current, "title", "题库"); }, "首页推广窗口未关闭");
    }
    return snapshot;
}

function mainDirectory() {
    var snapshot = directorySnapshot();
    if (findText(snapshot, "title", "题库") && findText(snapshot, "tv_menu_name", "题库")) return snapshot;
    for (var step = 0; step < 2 && !activityIs("HomePageNewActivity"); step++) {
        if (!activityIs("AnswerQuestionActivity") && !activityIs("AnswerSheetActivity")) {
            throw new Error("请打开医考帮题库首页，当前页面 " + currentActivity());
        }
        paced(function () { back(); });
        sleep(750);
    }
    if (!activityIs("HomePageNewActivity")) throw new Error("未能返回目录首页");
    snapshot = directorySnapshot();
    if (!findText(snapshot, "title", "题库")) {
        var bankTab = findText(snapshot, "tv_menu_name", "题库");
        if (!bankTab) throw new Error("医考帮题库首页被其他窗口遮挡");
        tapPaced(bankTab);
        snapshot = screen();
    }
    if (!findText(snapshot, "title", "题库")) throw new Error("未定位到医考帮题库");
    return snapshot;
}

function directoryRow(resource, label, upwards) {
    var h = device.height;
    var direction = upwards;
    var previousSignature = null;
    var stationary = 0;
    for (var step = 0; step <= 24; step++) {
        var snapshot = directorySnapshot();
        var item = findText(snapshot, resource, label);
        var viewport = (snapshot[resource === "tv_column_name" ? "scrollView" : "recyexpend"] || [])[0];
        if (item && viewport && item.bottom - item.top >= 24 &&
            item.y > viewport.top && item.y < viewport.bottom) return item;
        var signature = ["tv_column_name", "main_groups_tv_name", "main_child_tv_name"].map(function (key) {
            return (snapshot[key] || []).map(function (row) { return row.text + "@" + row.top; }).join("|");
        }).join("/");
        stationary = signature === previousSignature ? stationary + 1 : 0;
        previousSignature = signature;
        if (item && viewport) {
            direction = item.y < (viewport.top + viewport.bottom) / 2;
        } else if (stationary === 2 || step === 12) {
            direction = !direction;
        }
        if (step < 24 &&
            !(resource !== "tv_column_name" && scrollAccessible("recyexpend", direction)) &&
            !scrollAccessible("scrollView", direction)) {
            swipeVertical(Math.floor(h * 0.29), Math.floor(h * 0.79), direction);
        }
    }
    return null;
}

function openChapter(chapter) {
    var before = handledHomePrompts;
    try {
        return openChapterFromDirectory(chapter);
    } catch (error) {
        if (error.isPause || handledHomePrompts === before || !findText(directorySnapshot(), "title", "题库")) throw error;
        return openChapterFromDirectory(chapter);
    }
}

function openChapterFromDirectory(chapter) {
    mainDirectory();
    var section = directoryRow("tv_column_name", chapter.section, true);
    if (!section) throw new Error("目录缺少栏目 " + chapter.section);
    if (!section.selected) {
        tapPaced(section);
        waitScreen(function (current) {
            var selected = findText(current, "tv_column_name", chapter.section);
            return selected && selected.selected;
        }, "栏目切换后未显示为已选 " + chapter.section);
    }
    var category = directoryRow("main_groups_tv_name", chapter.category, false);
    if (!category) throw new Error("目录缺少分类 " + chapter.category);

    // Bring the category high enough that an expanded first child would be visible.
    if (category.y > device.height * 0.67) {
        var y = Math.floor(device.height * 0.74);
        swipeVertical(y - Math.floor(device.height * 0.25), y, false);
        category = findText(screen(), "main_groups_tv_name", chapter.category);
        if (!category) throw new Error("未能定位分类控件 " + chapter.category);
    }
    var snapshot = screen();
    var leaf = findText(snapshot, "main_child_tv_name", chapter.title);
    if (!leaf && !findText(snapshot, "main_child_tv_name", chapter.firstTitle)) {
        tapPaced(category);
    }
    var target = directoryRow("main_child_tv_name", chapter.title, false);
    if (!target) throw new Error("目录缺少章节 " + chapter.title);
    tapPaced(target);
    return waitScreen(function (current) {
        return activityIs("AnswerSheetActivity") && findText(current, "txt_actionbar_title", chapter.category) &&
            (current.questionList_item_tv || []).length;
    }, "未进入目标章节答题卡 " + chapter.title);
}

function chooseUnfilteredRecite(snapshot) {
    var filterRows = snapshot.labeid || [];
    var labels = ["斩题", "题型", "分类", "大纲", "模式"];
    if (filterRows.length !== labels.length || !labels.every(function (label, index) {
        return filterRows[index].text === label;
    })) throw new Error("答题卡筛选控件与预期不符");
    filterRows.forEach(function (row, index) {
        var wanted = index === 4 ? "背题模式" : "全部";
        var options = (screen().labeltext || []).filter(function (item) {
            return item.text === wanted && Math.abs(item.y - row.y) <= 12;
        });
        if (options.length !== 1) throw new Error("无法核对筛选项 " + row.text);
        if (!options[0].selected) tapPaced(options[0]);
    });
    var selected = (screen().labeltext || []).filter(function (item) { return item.selected; });
    if (selected.length !== 5 || selected.filter(function (item) { return item.text === "全部"; }).length !== 4 ||
        !selected.some(function (item) { return item.text === "背题模式"; })) {
        throw new Error("未确认所有筛选为『全部』且模式为『背题模式』");
    }
}

function openCard(number) {
    for (var step = 0; step <= 24; step++) {
        var snapshot = screen();
        var card = findText(snapshot, "questionList_item_tv", String(number));
        if (card) {
            tapPaced(card);
            return;
        }
        var cards = snapshot.questionList_item_tv || [];
        var first = cards[0];
        if (!first || step === 24) break;
        var h = device.height;
        var upwards = Number(first.text) > number;
        if (!scrollAccessible("questionList_GridView", upwards)) {
            swipeVertical(Math.floor(h * 0.35), Math.floor(h * 0.83), upwards);
        }
    }
    throw new Error("答题卡找不到原题号 " + number);
}

function reopenCard(chapter, number) {
    paced(function () { back(); });
    chooseUnfilteredRecite(waitScreen(function (current) {
        return activityIs("AnswerSheetActivity") && findText(current, "txt_actionbar_title", chapter.category) &&
            (current.questionList_item_tv || []).length;
    }, "未返回目标答题卡 " + chapter.title));
    openCard(number);
}

function questionAt(chapter, expected, recoverCard) {
    function chapterPage(snapshot) {
        var page = identity(snapshot);
        return activityIs("AnswerQuestionActivity") && page && page.total === chapter.count &&
            firstText(snapshot, "type") && firstText(snapshot, "unit") === chapter.title &&
            findText(snapshot, "include_title_center", chapter.category) ? page : null;
    }
    var message = "未核对到目标章节及题号 " + chapter.title + " " + expected + "/" + chapter.count;
    try {
        return waitScreen(function (snapshot) {
            var page = chapterPage(snapshot);
            return page && page.number === expected;
        }, message);
    } catch (error) {
        if (!recoverCard || error.message !== message) throw error;
        var observed = chapterPage(screen());
        if (!observed || observed.number === expected) throw error;
        reopenCard(chapter, expected);
        return questionAt(chapter, expected);
    }
}

function advanceQuestion() {
    paced(function () {
        var pager = id(pkg + ":id/questiondetails_viewPager").findOne(1000);
        if (!pager || !pager.scrollForward()) throw new Error("主翻页控件未推进");
    });
    sleep(500);
}
