using System;
using System.Text.RegularExpressions;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Rules
{
    public sealed class SafetyValidationResult
    {
        public bool IsAllowed { get; private set; }
        public string DenialReason { get; private set; }

        public static SafetyValidationResult Allow()
        {
            return new SafetyValidationResult { IsAllowed = true };
        }

        public static SafetyValidationResult Deny(string reason)
        {
            return new SafetyValidationResult { IsAllowed = false, DenialReason = reason };
        }
    }

    /// <summary>
    /// Hardcoded, adapter-independent safety redline.
    /// Enforces both explicit protected-path denylist and strict value-only allowlist.
    /// </summary>
    public static class ProtectedPathDenylist
    {
        private static readonly Regex OpenWithProgidsRegex = new Regex(
            @"^Software\\Classes\\\.[^\\]+\\OpenWithProgids$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex WorkBuddyCapabilitiesRegex = new Regex(
            @"^Software\\Classes\\WorkBuddy\.Capabilities\\FileAssociations$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex WorkBuddySupportedTypesRegex = new Regex(
            @"^Software\\Classes\\Applications\\WorkBuddy\.exe\\SupportedTypes$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex DoubaoAppProtocolCapabilitiesRegex = new Regex(
            @"^Software\\Doubao\\AppProtocolHandlers\\Doubao\.[A-Za-z0-9_]+\\Capabilities\\FileAssociations$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex DoubaoBrowserCapabilitiesRegex = new Regex(
            @"^Software\\Clients\\StartMenuInternet\\Doubao\.[A-Za-z0-9]{16,40}\\Capabilities\\FileAssociations$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex AllowedWorkBuddyProgIdRegex = new Regex(
            @"^WorkBuddy\.[A-Za-z0-9_]+$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex AllowedDoubaoProgIdRegex = new Regex(
            @"^(Doubao\.[A-Za-z0-9_]+|DoubaoHTM\.[A-Za-z0-9]{16,40}|DoubaoPDF\.[A-Za-z0-9]{16,40})$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        public static SafetyValidationResult ValidateValueMutation(
            RegistryHiveKind hive,
            string subKeyPath,
            string valueName)
        {
            if (hive != RegistryHiveKind.CurrentUser)
            {
                return SafetyValidationResult.Deny("首版仅允许操作 HKCU，HKLM 为严格只读报告范围。");
            }

            if (string.IsNullOrWhiteSpace(subKeyPath))
            {
                return SafetyValidationResult.Deny("拒绝空注册表路径。");
            }

            string normalizedPath = subKeyPath.Trim().Trim('\\');
            string valName = valueName ?? string.Empty;

            // 1. Hardcoded explicit denylist (independent of allowlist, ensures clear denial reasons)
            if (ContainsSegmentOrToken(normalizedPath, "UserChoice") ||
                ContainsSegmentOrToken(normalizedPath, "UserChoiceLatest"))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰 UserChoice / UserChoiceLatest 受保护默认应用键。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "UrlAssociations") ||
                ContainsSegmentOrToken(normalizedPath, "URLAssociations"))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰 UrlAssociations / URLAssociations 协议关联。");
            }

            if (string.Equals(valName, "NoOpenWith", StringComparison.OrdinalIgnoreCase))
            {
                return SafetyValidationResult.Deny("保护红线：严禁删除或修改 NoOpenWith 值。");
            }

            if (string.Equals(valName, "Markdown_backup", StringComparison.OrdinalIgnoreCase))
            {
                return SafetyValidationResult.Deny("保护红线：Markdown_backup 为历史只读报告项，禁止自动修改。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "Explorer\\FileExts") ||
                ContainsSegmentOrToken(normalizedPath, "OpenWithList") ||
                string.Equals(valName, "MRUList", StringComparison.OrdinalIgnoreCase))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰 Explorer\\FileExts、OpenWithList 或 MRUList。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "ApplicationAssociationToasts"))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰 ApplicationAssociationToasts。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "RegisteredApplications"))
            {
                return SafetyValidationResult.Deny("保护红线：首版仅删值模式禁止修改 RegisteredApplications。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "App Paths"))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰 App Paths。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "Uninstall"))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰 Uninstall 卸载信息。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "DoubaoImeIdentity"))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰未证实归属的 DoubaoImeIdentity。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "WbXdeskSvc") ||
                ContainsSegmentOrToken(normalizedPath, "CurrentControlSet\\Services"))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰系统服务及 WbXdeskSvc。");
            }

            if (ContainsSegmentOrToken(normalizedPath, "CLSID") ||
                ContainsSegmentOrToken(normalizedPath, "AppUserModelId") ||
                ContainsSegmentOrToken(normalizedPath, "Notifications\\Settings") ||
                normalizedPath.IndexOf("B8A67BE8-83D6-4C54-8891-BF0FD45B905D", StringComparison.OrdinalIgnoreCase) >= 0 ||
                normalizedPath.IndexOf("7B0250C3-6212-4D0D-9B0F-834F51FE7105", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰通知 COM CLSID / AppUserModelId / 通知设置。");
            }

            if (IsPrivateProtocolPath(normalizedPath))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰私有协议（workbuddy/buddy-app/doubao/doubaoapp）。");
            }

            if (normalizedPath.StartsWith(@"Software\Classes\DoubaoHTM.", StringComparison.OrdinalIgnoreCase) ||
                normalizedPath.StartsWith(@"Software\Classes\DoubaoPDF.", StringComparison.OrdinalIgnoreCase))
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰 DoubaoHTM.*/DoubaoPDF.* 类键（浏览器 URL 协议仍依赖它）。");
            }

            if (normalizedPath.IndexOf("Policies", StringComparison.OrdinalIgnoreCase) >= 0 ||
                normalizedPath.IndexOf("Environment", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                return SafetyValidationResult.Deny("保护红线：严禁触碰策略键或环境变量（更新策略保持默认保留）。");
            }

            // Unnamed default values (e.g. direct extension default on Software\Classes\.md) are ALWAYS protected in v1
            if (string.IsNullOrEmpty(valName))
            {
                return SafetyValidationResult.Deny("保护红线：严禁修改或删除注册表默认空名值（如直接扩展名默认 ProgID）。");
            }

            // 2. Strict allowlist of the exact permitted value-only advertisement slots
            if (OpenWithProgidsRegex.IsMatch(normalizedPath))
            {
                if (!AllowedWorkBuddyProgIdRegex.IsMatch(valName) && !AllowedDoubaoProgIdRegex.IsMatch(valName))
                {
                    return SafetyValidationResult.Deny("值名 '" + valName + "' 不属于允许清理的 WorkBuddy / Doubao ProgID 白名单。");
                }
                if (string.Equals(valName, "WorkBuddy.Capabilities", StringComparison.OrdinalIgnoreCase))
                {
                    return SafetyValidationResult.Deny("Capabilities 名称不允许作为 OpenWithProgids 清理目标。");
                }
                return SafetyValidationResult.Allow();
            }

            if (WorkBuddyCapabilitiesRegex.IsMatch(normalizedPath) ||
                WorkBuddySupportedTypesRegex.IsMatch(normalizedPath) ||
                DoubaoAppProtocolCapabilitiesRegex.IsMatch(normalizedPath) ||
                DoubaoBrowserCapabilitiesRegex.IsMatch(normalizedPath))
            {
                if (!valName.StartsWith(".", StringComparison.Ordinal) || valName.Length < 2 || valName.IndexOf('\\') >= 0)
                {
                    return SafetyValidationResult.Deny("FileAssociations / SupportedTypes 仅允许清理合法的 .ext 扩展名值。");
                }
                return SafetyValidationResult.Allow();
            }

            return SafetyValidationResult.Deny("路径 '" + normalizedPath + "' 不在首版允许的仅删值广告槽位白名单内。");
        }

        private static bool IsPrivateProtocolPath(string normalizedPath)
        {
            string[] prefixes = new[]
            {
                @"Software\Classes\workbuddy",
                @"Software\Classes\buddy-app",
                @"Software\Classes\doubao",
                @"Software\Classes\doubaoapp"
            };

            foreach (string prefix in prefixes)
            {
                if (string.Equals(normalizedPath, prefix, StringComparison.OrdinalIgnoreCase) ||
                    normalizedPath.StartsWith(prefix + @"\", StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            return false;
        }

        private static bool ContainsSegmentOrToken(string path, string token)
        {
            if (string.IsNullOrEmpty(path) || string.IsNullOrEmpty(token)) return false;
            int idx = path.IndexOf(token, StringComparison.OrdinalIgnoreCase);
            while (idx >= 0)
            {
                bool leftOk = idx == 0 || path[idx - 1] == '\\';
                int end = idx + token.Length;
                bool rightOk = end == path.Length || path[end] == '\\';
                if (leftOk && rightOk) return true;
                idx = path.IndexOf(token, idx + 1, StringComparison.OrdinalIgnoreCase);
            }
            return false;
        }
    }
}
