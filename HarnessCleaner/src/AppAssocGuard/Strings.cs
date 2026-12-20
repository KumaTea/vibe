namespace AppAssocGuard
{
    /// <summary>
    /// 集中管理 Harness Cleaner 全部界面与命令行文案。
    /// 修改此文件中的字符串后，运行 scripts\remote-build.ps1 即可快速重新编译生成新的 dist\HarnessCleaner.exe。
    /// </summary>
    public static class Strings
    {
        // ==================== 应用品牌与窗口标题 ====================
        public const string AppName = "Harness Cleaner";
        public const string MainWindowTitle = "Harness Cleaner";
        public const string SidebarBrandTitle = "Harness Cleaner";
        public const string SidebarBrandSubtitle = "关联净化 · 更新控制";
        public const string SidebarFooter = "安全原则：\n• 仅删值，绝不删树\n• 事务日志可回滚\n• 禁用更新独立可选";

        // ==================== 左侧侧边栏入口 ====================
        public const string NavAllTitle = "全部";
        public const string NavAllGlyph = "全";
        public const string NavAllSubtitleFormat = "{0} 条路由";
        public const string NavWorkBuddyTitle = "WorkBuddy";
        public const string NavWorkBuddyGlyph = "W";
        public const string NavDoubaoTitle = "豆包";
        public const string NavDoubaoGlyph = "豆";
        public const string NavScanningSubtitle = "扫描中...";
        public const string NavInstalledFormat = "{0} · {1} 项";
        public const string NavNotInstalledFormat = "未安装 · {0} 项";
        public const string StatusInstalledDefault = "已安装";

        // ==================== 顶部视图标题与摘要 ====================
        public const string ViewTitleAll = "全部应用 — 全局文件关联审计与统一修复";
        public const string ViewTitleWorkBuddyFormat = "WorkBuddy — 专属文件关联修复 ({0})";
        public const string ViewTitleDoubaoFormat = "豆包电脑版 — 专属文件关联修复 ({0})";
        public const string LabelInstalledSuffix = "已安装";
        public const string LabelNotInstalledSuffix = "未安装";
        public const string BtnOpenDefaultApps = "打开默认应用设置";
        public const string InitialSummaryBanner = "首屏仅执行只读扫描，不修改注册表或文件，不触发 Shell 刷新。";

        public const string SummaryAllFormat = "共检出 {0} 条路由（{1} 个去重扩展名，{2} 个物理广告值）；显式默认阻止 {3} 项，兜底默认 {4} 项。";
        public const string SummaryWorkBuddyFormat = "检出 {0} 条路由（{1} 个扩展名，{2} 个物理值）；修复标记 Marker={3}（仅只读保留，绝不伪造）。";
        public const string SummaryDoubaoFormat = "检出 {0} 条路由（{1} 个去重扩展名，{2} 个物理值）；浏览器动态后缀={3}（保留 13 个 URL 协议）。";
        public const string SummaryRunningProcessWarnFormat = "  [警告：运行中进程 {0}，清理前请先退出！]";
        public const string SummaryIdleHint = "  [目标进程未运行]";

        // ==================== 标签页名称 ====================
        public const string TabRoutes = "1. 关联清单与勾选";
        public const string TabPreview = "2. 精确变更预览";
        public const string TabDiagnostics = "3. 只读诊断与红线";
        public const string TabJournal = "4. 事务日志与回滚";
        public const string TabUpdateControl = "5. 禁用更新 (可选)";

        // ==================== Tab 1: 关联清单 ====================
        public const string BtnSelectRecommended = "勾选推荐项";
        public const string BtnSelectAllView = "全选当前视图";
        public const string BtnClearView = "取消勾选";
        public const string BtnDoubaoDocs = "+ 豆包文档(6类)";
        public const string BtnDoubaoImage = "+ 豆包图片(16项)";
        public const string BtnDoubaoBrowserToggle = "切换豆包浏览器(9项)";

        public const string ColAppCheck = "应用 / 勾选";
        public const string ColGroup = "分组";
        public const string ColExtension = "扩展名";
        public const string ColProgId = "ProgID";
        public const string ColSlotCount = "槽位";
        public const string ColEffectiveDefault = "当前默认处理程序";
        public const string ColStatusNotes = "状态与提示";

        public const string EffectiveNone = "<无/未设置>";
        public const string TagExplicitBlocked = "[已阻止] 显式默认应用";
        public const string TagImplicitFallback = "无其他应用兜底默认（可清理）";
        public const string TagUnverifiedReadOnly = "[只读] 归属未验证";
        public const string TagCleanable = "可安全清理";
        public const string TagDualRouteSameApp = "同应用双重路由";
        public const string TagCrossAppOverlap = "跨应用重叠";
        public const string TagCloudRetrigger = "启动受云控可能重注册";
        public const string TagKeepUrlProtocols = "保留URL协议";

        // ==================== Tab 2: 精确变更预览 ====================
        public const string PreviewHeaderEmpty = "计划预览（尚未勾选条目）";
        public const string PreviewHeaderFormat = "当前计划 {0}：拟删除 {1} 个注册表值（仅删值，绝不删树），跳过 {2} 项，残余路由提醒 {3} 条";
        public const string PreviewNoResidual = "无残余双重路由提醒。所有已勾选扩展名在本次计划中均无遗留路由。";

        public const string ColSeq = "序号";
        public const string ColAction = "操作";
        public const string ColHiveView = "Hive / 视图";
        public const string ColSubKey = "注册表子键";
        public const string ColValueName = "值名";
        public const string ColValueKind = "类型";
        public const string ColCurrentData = "当前数据";

        // ==================== Tab 3: 只读诊断与保护红线 ====================
        public const string MarkerSectionHeader = "=== WorkBuddy officeFileAssociationsRepairMarker 只读解析（绝不伪造） ===";
        public const string MarkerNotApplicable = "状态：未安装 WorkBuddy 或不适用。";
        public const string MarkerSummaryFormat = "状态：{0} | 段数：{1} | 版本：{2} | Scope：{3} | 扩展名数：{4}";
        public const string MarkerAdvicePrefix = "建议：";
        public const string MarkerMismatchPrefix = "失配详情：";

        public const string ColDiagCategory = "类别";
        public const string ColDiagProduct = "应用";
        public const string ColDiagSeverity = "级别";
        public const string ColDiagTitle = "标题";
        public const string ColDiagLocation = "位置";
        public const string ColDiagDetail = "说明";

        // ==================== Tab 4: 事务日志与安全回滚 ====================
        public const string LabelBackupDir = "备份日志目录：";
        public const string BtnBrowseDir = "选择目录...";
        public const string BtnRefreshJournals = "刷新列表";
        public const string BtnRollbackSelected = "安全回滚选中日志";

        public const string ColJournalFile = "日志文件";
        public const string ColJournalTime = "时间 (UTC)";
        public const string ColJournalStatus = "状态";
        public const string ColJournalCount = "条目";
        public const string ColJournalPlanId = "PlanId";

        // ==================== Tab 5: 可选禁用自动更新 ====================
        public const string UpdateControlIntro =
            "本页面提供完全独立于“文件关联清理”的可选自动更新控制开关（默认保留两款软件的自动更新，除非您在此主动点击启用）。\r\n" +
            "提示：禁用自动更新后将不再自动获取安全修复；两项开关均完全可逆，随时可一键恢复默认自动更新。";

        public const string UpdateWbCardTitle = "WorkBuddy 自动更新控制";
        public const string UpdateWbMechanism =
            "控制方式（参考 WorkBuddyGuard 与 5.13.2 源码实测）：\r\n" +
            "1. 设置当前用户环境变量 WORKBUDDY_UPDATE_URL = http://127.0.0.1:1/workbuddy-update-blocked\r\n" +
            "2. 在 .workbuddy\\app\\app-config.json 中写入 \"startupForceAutoUpdate\": false（完整保留其他字段并备份原值）";
        public const string BtnDisableWbUpdate = "禁用 WorkBuddy 自动更新";
        public const string BtnRestoreWbUpdate = "恢复 WorkBuddy 自动更新";

        public const string UpdateDbCardTitle = "豆包电脑版 自动更新控制";
        public const string UpdateDbMechanism =
            "控制方式（基于 Doubao.dll CheckUpdateAllowed 二进制实测原生开关）：\r\n" +
            "1. 设置当前用户环境变量 VULCAN_UPDATE_DISALLOW_AUTO_UPDATE = 1（修改后需重启豆包生效）\r\n" +
            "注：若服务端触发最低版本强制更新锁定，仍可能弹出升级提示。";
        public const string BtnDisableDbUpdate = "禁用豆包自动更新";
        public const string BtnRestoreDbUpdate = "恢复豆包自动更新";

        public const string UpdateStatusBlocked = "当前状态：已禁用自动更新";
        public const string UpdateStatusPartial = "当前状态：部分禁用（建议统一启用或恢复）";
        public const string UpdateStatusEnabled = "当前状态：默认保留自动更新（未干预）";

        // ==================== 底部操作栏与弹窗 ====================
        public const string BottomScanning = "正在执行只读扫描...";
        public const string BottomStatusFormat = "只读扫描完成 ({0:HH:mm:ss}) | 视图={1} | 拟删值={2} 项 | {3}";
        public const string BtnRescan = "重新扫描 (只读)";
        public const string BtnExportReport = "导出脱敏报告";
        public const string BtnExecuteClean = "执行安全清理...";

        public const string DialogScanErrorTitle = "扫描错误";
        public const string DialogPolicyBlockedTitle = "已按安全策略拦截";
        public const string DialogConfirmCleanTitle = "确认执行安全清理";
        public const string DialogRunningProcTitle = "检测到目标进程正在运行";
        public const string DialogCleanDoneTitle = "清理完成";
        public const string DialogCleanAbortedTitle = "清理中止/已回滚";
        public const string DialogExportSuccessTitle = "导出成功";
        public const string DialogConfirmRollbackTitle = "确认安全回滚";
        public const string DialogRollbackDoneTitle = "回滚完成";
        public const string DialogRollbackWarnTitle = "回滚结果（含冲突或拦截）";
        public const string DialogUpdateControlTitle = "更新控制操作结果";

        // ==================== 命令行提示 ====================
        public const string CliBanner = "Harness Cleaner Read-Only Scan Report (ZERO writes performed)";
        public const string CliHelpHeader = "Harness Cleaner - WorkBuddy & Doubao File Association Cleaner & Update Control";
    }
}
