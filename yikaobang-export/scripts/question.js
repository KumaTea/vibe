// Question readers adapted from the MuMu-verified pilot.
var ids = {
    unit: "questiondetails_tv_title",
    number: "pagenumtv",
    type: "typeStr",
    stem: "titletv",
    tabs: "tv_column_name",
    option: "QuestionOptions_item_tv_content",
    answer: "questiondetails_tv_Answer",
    outline: "questiondetails_tv_outline",
    point: "questiondetails_tv_content_ques1",
    explanation: "questiondetails_tv_contents",
    source: "sourcetv",
    statistics: "questiondetails_tv_statistics",
    difficulty: "textView_difficulty",
    difficultyContainer: "questiondetails_layout_diff",
    tags: "bqview",
    updated: "tv_edit_time",
    corrections: "tv_correction",
    list: "pinnedSectionListView"
};

function screen() {
    checkStop();
    if (currentPackage() !== pkg) throw new Error("医考帮已离开前台");
    var matches = packageName(pkg).find();
    var result = {};
    for (var i = 0; i < matches.size(); i++) {
        var node = matches.get(i);
        var id = String(node.id() || "").split(":id/").pop();
        var b = node.bounds();
        if (!id || b.right <= b.left || b.bottom <= b.top) continue;
        if (id === "alertTitle" || id === "tv_dialog_title") throw new Error("医考帮出现弹窗，请检查模拟器");
        (result[id] || (result[id] = [])).push({
            resource: id, className: String(node.className()), text: String(node.text() || ""),
            x: b.centerX(), y: b.centerY(), top: b.top, bottom: b.bottom,
            selected: node.selected(), scrollable: node.scrollable()
        });
        if (id === ids.difficulty || id === ids.difficultyContainer) {
            var difficulty = result[id][result[id].length - 1];
            difficulty.description = String(node.desc() || "");
            difficulty.right = b.right;
        }
    }
    return result;
}

function get(snapshot, key) {
    return snapshot[ids[key]] || [];
}

function firstText(snapshot, key) {
    var values = get(snapshot, key).filter(function (item) { return item.text; });
    return values.length ? values[0].text : null;
}

function identity(snapshot) {
    var label = firstText(snapshot, "number") || "";
    var match = label.match(/^(\d+)\s*\/\s*(\d+)$/);
    if (!match) return null;
    return { number: Number(match[1]), total: Number(match[2]), label: label };
}

function scrollList(snapshot, upwards, shortStep) {
    var list = get(snapshot, "list")[0];
    if (!list) throw new Error("Question list is missing");
    var upper = list.top + Math.round((list.bottom - list.top) * (shortStep ? 0.34 : 0.18));
    var lower = list.top + Math.round((list.bottom - list.top) * (shortStep ? 0.66 : 0.82));
    swipe(list.x, upwards ? upper : lower, list.x, upwards ? lower : upper, shortStep ? 620 : 360);
    sleep(400);
    var after = screen();
    if (!shortStep && JSON.stringify(after) === JSON.stringify(snapshot) && scrollAccessible(ids.list, upwards)) return screen();
    return after;
}

function sorted(nodes, key) {
    return nodes.slice().sort(function (a, b) { return a[key] - b[key]; });
}

function questionStatistics(text) {
    if (!text) return null;
    var favorites = text.match(/本题\s*(\d+)\s*人收藏/);
    var overall = text.match(/全部考生作答\s*(\d+)\s*次\s*[，,]\s*对\s*(\d+)\s*次\s*[，,]\s*正确率\s*(\d+(?:\.\d+)?)\s*[%％]/);
    return {
        text: text,
        favorite_count: favorites ? Number(favorites[1]) : null,
        all_attempts: overall ? Number(overall[1]) : null,
        all_correct: overall ? Number(overall[2]) : null,
        all_accuracy_percent: overall ? Number(overall[3]) : null
    };
}

function difficultyText(snapshot) {
    var nodes = get(snapshot, "difficulty").concat(get(snapshot, "difficultyContainer"));
    for (var i = 0; i < nodes.length; i++) {
        var text = (nodes[i].description || nodes[i].text).trim();
        if (text && !/^难度\s*[：:]?$/.test(text)) return text;
    }
    return null;
}

function readPart(start, isCase, existing) {
    var snapshot = start;
    var item = { stem: null, options: [], answer: null, outline: null, point: null, explanation: null, source: null };
    var choices = {};
    var tags = [];
    var fields = ["answer", "outline", "point", "explanation", "source", "updated"];
    var statistics = null;
    item.difficulty = null;
    function readVisible(snapshot) {
        var stems = sorted(get(snapshot, "stem"), "y");
        var subStem = stems[stems.length - 1];
        if (!item.stem && subStem && (!isCase || stems.length > 1)) item.stem = subStem.text;
        get(snapshot, "option").forEach(function (option) {
            var match = option.text.match(/^([A-Z])[.．、]/);
            if (match) choices[match[1]] = option.text;
        });
        fields.forEach(function (field) { item[field] = item[field] || firstText(snapshot, field); });
        statistics = firstText(snapshot, "statistics") || statistics;
        item.difficulty = item.difficulty || difficultyText(snapshot);
        if (existing) {
            if (config.captureStars && item.difficulty_stars == null) item.difficulty_stars = visibleDifficultyStars(snapshot);
            var correction = (firstText(snapshot, "corrections") || "").match(/^\s*(\d+)\s*条纠错\s*$/);
            if (correction) item.correction_count = Number(correction[1]);
        }
        get(snapshot, "tags").forEach(function (tag) {
            if (tag.text && tag.text !== "点击为本题添加标签" && tags.indexOf(tag.text) === -1) tags.push(tag.text);
        });
    }
    function orderedOptions() {
        return Object.keys(choices).sort();
    }
    function optionsAreConsecutive(letters) {
        return letters.every(function (letter, index) { return letter.charCodeAt(0) === 65 + index; });
    }
    for (var pass = 0; pass < 9; pass++) {
        readVisible(snapshot);
        if (item.explanation && item.answer && Object.keys(choices).length >= 2) break;
        if (pass < 8) {
            var after = scrollList(snapshot, false);
            if (JSON.stringify(snapshot) === JSON.stringify(after)) break;
            snapshot = after;
        }
    }
    var letters = orderedOptions();
    // A tall image can leave the first option between two forward snapshots.
    for (var back = 0; back < 8 && letters.length && !optionsAreConsecutive(letters); back++) {
        var earlier = scrollList(snapshot, true, true);
        if (JSON.stringify(snapshot) === JSON.stringify(earlier)) break;
        snapshot = earlier;
        readVisible(snapshot);
        letters = orderedOptions();
    }
    if (existing) {
        var tailStart = snapshot;
        for (var seek = 0; seek < 6 &&
            ((config.captureStars && item.difficulty_stars == null) || (!existing.statistics && !statistics)); seek++) {
            var above = scrollList(snapshot, true, true);
            if (JSON.stringify(snapshot) === JSON.stringify(above)) break;
            snapshot = above;
            readVisible(snapshot);
        }
        if (snapshot !== tailStart) {
            // Return to the explanation area before checking its footer.
            for (var down = 0; down < seek && !item.updated; down++) {
                var below = scrollList(snapshot, false, true);
                if (JSON.stringify(snapshot) === JSON.stringify(below)) break;
                snapshot = below;
                readVisible(snapshot);
            }
        }
        for (var tail = 0; tail < 4 && needsVisibleFooter(existing, item, snapshot); tail++) {
            var later = scrollList(snapshot, false, true);
            if (JSON.stringify(snapshot) === JSON.stringify(later)) break;
            snapshot = later;
            readVisible(snapshot);
        }
    }
    item.options = letters.map(function (letter) { return { label: letter, text: choices[letter] }; });
    var answer = (item.answer || "").match(/答案\s*[：:]?\s*([A-Z][A-Z、,， /]*)/);
    var answerKeys = answer ? answer[1].match(/[A-Z]/g) : [];
    if (!item.stem || letters.length < 2 || !optionsAreConsecutive(letters) || !answerKeys.length ||
        answerKeys.some(function (key) { return !choices[key]; }) || !item.explanation) {
        throw new Error("Incomplete question part " + JSON.stringify({ options: letters, answer: item.answer, stem: !!item.stem, explanation: !!item.explanation }));
    }
    item.answer_keys = answerKeys;
    item.statistics = questionStatistics(statistics);
    item.tags = tags;
    return { item: item, end: snapshot };
}

function readQuestion(start, page) {
    var type = firstText(start, "type");
    var tabs = sorted(get(start, "tabs"), "x").filter(function (tab) { return /^第\d+问$/.test(tab.text); });
    var question = {
        chapter: firstText(start, "unit"), number: page.number,
        displayed_total: page.total, displayed_label: page.label, type: type
    };
    if (!tabs.length) {
        if (type && /A3|A4|案例/.test(type)) throw new Error("Case has no visible subquestion tabs");
        var part = readPart(start, false);
        question.question = part.item;
        return { question: question, end: part.end };
    }

    start = showCaseHeader(start);
    var stems = sorted(get(start, "stem"), "y");
    if (stems.length !== 2) throw new Error("Case does not show exactly two stems");
    // Some single questions have related tabs with nonconsecutive card numbers.
    if (/^A[12]/.test(type || "") && !stems[0].text.trim()) {
        var current = identity(start);
        if (!current || current.number !== page.number || current.total !== page.total) {
            throw new Error("Related question card number changed");
        }
        var single = readPart(start, true);
        question.question = single.item;
        return { question: question, end: single.end, relatedTabs: true };
    }
    question.shared_stem = stems[0].text;
    question.sub_questions = [];
    var snapshot = start;
    for (var i = 0; i < tabs.length; i++) {
        if (tabs[i].text !== "第" + (i + 1) + "问") throw new Error("Case tabs are not consecutive");
        if (i > 0) {
            snapshot = showCaseHeader(snapshot);
            var anchor = get(snapshot, "tabs").filter(function (tab) { return tab.text === tabs[i].text; })[0];
            if (!anchor) throw new Error("Cannot return to case tab " + tabs[i].text);
            tapPaced(anchor);
            sleep(650);
            snapshot = showCaseHeader(screen());
            var changed = sorted(get(snapshot, "stem"), "y");
            var observed = identity(snapshot);
            if (changed.length !== 2 || changed[0].text !== question.shared_stem || !observed || observed.total !== page.total) {
                throw new Error("Subquestion change could not be verified " + tabs[i].text);
            }
            if (observed.number !== page.number + i) {
                // The group can contain cards that appear elsewhere in the same chapter.
                question.question = question.sub_questions[0];
                delete question.question.tab;
                delete question.sub_questions;
                return { question: question, end: snapshot, relatedTabs: true };
            }
            if (changed[1].text === question.sub_questions[i - 1].stem) {
                throw new Error("Subquestion change could not be verified " + tabs[i].text);
            }
        }
        var read = readPart(snapshot, true);
        read.item.tab = tabs[i].text;
        question.sub_questions.push(read.item);
        snapshot = read.end;
    }
    return { question: question, end: snapshot };
}

function showCaseHeader(snapshot) {
    for (var up = 0; up < 8; up++) {
        if (identity(snapshot) && get(snapshot, "tabs").length && get(snapshot, "stem").length === 2) break;
        var previous = snapshot;
        snapshot = scrollList(snapshot, true);
        if (JSON.stringify(snapshot) === JSON.stringify(previous)) break;
    }
    return snapshot;
}

