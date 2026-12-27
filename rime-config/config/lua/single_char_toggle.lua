-- 0 键临时切换单字模式（模式 A：单字置顶、词组排后）
-- 仅在常规中文拼写（abc tag + 有候选菜单 + 非功能模式）时拦截主键盘 0，
-- 不影响普通数字 10、小键盘 0、N 日期或 U Unicode 等模式。
--
-- 可在 wanxiang.custom.yaml 中配置：
--   single_char_toggle:
--     exit_on_select: true      # 选完当前字立即退出单字模式（含长句中局部选字）
--     exit_on_input: false      # 进入单字模式后继续输入字母是否退出
--     exit_on_backspace: false  # 进入单字模式后按退格键是否退出

local wanxiang = require("wanxiang/wanxiang")

local OPTION_NAME = "single_char_toggle"
local PROMPT_TEXT = " 〔单字〕"
local MAX_BUFFER_OTHERS = 200
local KEY_0 = 0x30
local KEY_BACKSPACE = 0xFF08

local function get_bool_or_default(cfg, path, default_val)
    if not cfg then
        return default_val
    end
    local ok, val = pcall(function()
        return cfg:get_bool(path)
    end)
    if ok and val ~= nil then
        return val
    end
    return default_val
end

local function is_single_zh_char(s)
    if not s or #s < 3 then
        return false
    end
    if utf8 and utf8.len then
        return utf8.len(s) == 1
    end
    local _, count = string.gsub(s, "[^\128-\193]", "")
    return count == 1
end

local function clear_prompt_if_ours(ctx)
    local comp = ctx and ctx.composition
    local seg = comp and not comp:empty() and comp:back() or nil
    if seg and seg.prompt == PROMPT_TEXT then
        seg.prompt = ""
    end
end

local function exit_single_char(env, ctx, should_refresh)
    if env.resetting or not ctx or not ctx:get_option(OPTION_NAME) then
        return
    end
    env.resetting = true
    ctx:set_option(OPTION_NAME, false)
    clear_prompt_if_ours(ctx)
    if should_refresh and ctx:is_composing() and ctx:has_menu() and ctx.refresh_non_confirmed_composition then
        ctx:refresh_non_confirmed_composition()
    end
    env.resetting = false
end

local P = {}

function P.init(env)
    local cfg = env.engine and env.engine.schema and env.engine.schema.config
    env.exit_on_select = get_bool_or_default(cfg, "single_char_toggle/exit_on_select", true)
    env.exit_on_input = get_bool_or_default(cfg, "single_char_toggle/exit_on_input", false)
    env.exit_on_backspace = get_bool_or_default(cfg, "single_char_toggle/exit_on_backspace", false)
    env.resetting = false

    local ctx = env.engine and env.engine.context
    if not ctx then
        return
    end

    env.conn_select = ctx.select_notifier:connect(function(c)
        if env.exit_on_select then
            exit_single_char(env, c, true)
        end
    end)

    env.conn_commit = ctx.commit_notifier:connect(function(c)
        exit_single_char(env, c, false)
    end)

    env.conn_update = ctx.update_notifier:connect(function(c)
        if (c.input or "") == "" then
            exit_single_char(env, c, false)
        end
    end)
end

function P.fini(env)
    if env.conn_select then
        env.conn_select:disconnect()
        env.conn_select = nil
    end
    if env.conn_commit then
        env.conn_commit:disconnect()
        env.conn_commit = nil
    end
    if env.conn_update then
        env.conn_update:disconnect()
        env.conn_update = nil
    end
    env.resetting = nil
end

function P.func(key, env)
    if key:release() then
        return wanxiang.RIME_PROCESS_RESULTS.kNoop
    end

    local ctx = env.engine and env.engine.context
    if not ctx then
        return wanxiang.RIME_PROCESS_RESULTS.kNoop
    end

    local kc = key.keycode
    local has_mod = key:ctrl() or key:alt() or key:super()

    -- 已在单字模式中：按配置决定继续输入字母或按退格时是否自动退出
    if ctx:get_option(OPTION_NAME) and not has_mod then
        if env.exit_on_backspace and kc == KEY_BACKSPACE then
            exit_single_char(env, ctx, false)
            return wanxiang.RIME_PROCESS_RESULTS.kNoop
        end
        if env.exit_on_input and ((kc >= 0x41 and kc <= 0x5A) or (kc >= 0x61 and kc <= 0x7A)) then
            exit_single_char(env, ctx, false)
            return wanxiang.RIME_PROCESS_RESULTS.kNoop
        end
    end

    if kc ~= KEY_0 or has_mod then
        return wanxiang.RIME_PROCESS_RESULTS.kNoop
    end

    if not ctx:is_composing() or not ctx:has_menu() then
        return wanxiang.RIME_PROCESS_RESULTS.kNoop
    end
    if wanxiang.is_function_mode and wanxiang.is_function_mode(ctx) then
        return wanxiang.RIME_PROCESS_RESULTS.kNoop
    end

    local comp = ctx.composition
    local seg = comp and not comp:empty() and comp:back() or nil
    if not seg or not seg:has_tag("abc") then
        return wanxiang.RIME_PROCESS_RESULTS.kNoop
    end

    local next_state = not ctx:get_option(OPTION_NAME)
    ctx:set_option(OPTION_NAME, next_state)
    if not next_state then
        clear_prompt_if_ours(ctx)
    end
    if ctx.refresh_non_confirmed_composition then
        ctx:refresh_non_confirmed_composition()
    end
    return wanxiang.RIME_PROCESS_RESULTS.kAccepted
end

local F = {}

function F.func(input, env)
    local ctx = env.engine and env.engine.context
    if not ctx or not ctx:get_option(OPTION_NAME) then
        for cand in input:iter() do
            yield(cand)
        end
        return
    end

    local comp = ctx.composition
    local seg = comp and not comp:empty() and comp:back() or nil
    if seg and seg:has_tag("abc") then
        seg.prompt = PROMPT_TEXT
    end

    local others = {}
    local others_count = 0
    for cand in input:iter() do
        if is_single_zh_char(cand.text) then
            yield(cand)
        elseif others_count < MAX_BUFFER_OTHERS then
            others_count = others_count + 1
            others[others_count] = cand
        end
    end

    for i = 1, others_count do
        yield(others[i])
    end
end

return { P = P, F = F }
