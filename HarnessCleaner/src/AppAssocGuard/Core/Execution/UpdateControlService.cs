using System;
using System.Collections.Generic;
using System.IO;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Json;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Execution
{
    public enum UpdateBlockState
    {
        DefaultEnabled = 0,
        PartiallyDisabled = 1,
        Disabled = 2
    }

    public sealed class UpdateControlStatus
    {
        public UpdateBlockState WorkBuddyState { get; set; }
        public string WorkBuddyEnvValue { get; set; }
        public bool? WorkBuddyStartupForceAutoUpdate { get; set; }
        public string WorkBuddyConfigPath { get; set; }
        public string WorkBuddyDetail { get; set; }

        public UpdateBlockState DoubaoState { get; set; }
        public string DoubaoEnvValue { get; set; }
        public string DoubaoDetail { get; set; }
    }

    /// <summary>
    /// Independent, opt-in, fully reversible auto-update control for WorkBuddy and Doubao.
    /// Completely decoupled from file-association cleanup plans.
    /// </summary>
    public sealed class UpdateControlService
    {
        public const string WorkBuddyEnvName = "WORKBUDDY_UPDATE_URL";
        public const string WorkBuddyBlockedUrl = "http://127.0.0.1:1/workbuddy-update-blocked";
        public const string DoubaoEnvName = "VULCAN_UPDATE_DISALLOW_AUTO_UPDATE";
        public const string DoubaoEnvBlockedValue = "1";
        private const string EnvironmentSubKey = "Environment";

        private readonly IRegistryStore _registry;
        private readonly IFileSystem _fs;
        private readonly IShellNotifier _shellNotifier;
        private readonly IEnvironmentContext _env;

        public UpdateControlService(
            IRegistryStore registry,
            IFileSystem fs,
            IShellNotifier shellNotifier,
            IEnvironmentContext env)
        {
            _registry = registry ?? throw new ArgumentNullException(nameof(registry));
            _fs = fs ?? throw new ArgumentNullException(nameof(fs));
            _shellNotifier = shellNotifier ?? throw new ArgumentNullException(nameof(shellNotifier));
            _env = env ?? throw new ArgumentNullException(nameof(env));
        }

        public UpdateControlStatus InspectStatus()
        {
            var status = new UpdateControlStatus();

            // 1. WorkBuddy
            string wbEnv = _registry.ReadValue(
                RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, EnvironmentSubKey, WorkBuddyEnvName)
                ?.GetStringValueOrNull();
            bool wbEnvBlocked = !string.IsNullOrWhiteSpace(wbEnv);

            string wbConfigPath = GetWorkBuddyAppConfigPath();
            bool? startupForce = null;
            if (_fs.FileExists(wbConfigPath))
            {
                try
                {
                    var obj = StrictJson.ParseObject(_fs.ReadAllText(wbConfigPath));
                    if (obj.TryGetValue("startupForceAutoUpdate", out object v) && v is bool b)
                    {
                        startupForce = b;
                    }
                }
                catch { }
            }

            bool wbCfgBlocked = startupForce.HasValue && startupForce.Value == false;

            status.WorkBuddyEnvValue = wbEnv;
            status.WorkBuddyStartupForceAutoUpdate = startupForce;
            status.WorkBuddyConfigPath = wbConfigPath;
            status.WorkBuddyState = (wbEnvBlocked && wbCfgBlocked)
                ? UpdateBlockState.Disabled
                : ((wbEnvBlocked || wbCfgBlocked) ? UpdateBlockState.PartiallyDisabled : UpdateBlockState.DefaultEnabled);
            status.WorkBuddyDetail = string.Format(
                "环境变量 {0}={1}；app-config.json startupForceAutoUpdate={2}",
                WorkBuddyEnvName,
                string.IsNullOrEmpty(wbEnv) ? "<未设置>" : wbEnv,
                startupForce.HasValue ? startupForce.Value.ToString().ToLowerInvariant() : "<未显式设置>");

            // 2. Doubao
            string dbEnv = _registry.ReadValue(
                RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, EnvironmentSubKey, DoubaoEnvName)
                ?.GetStringValueOrNull();
            bool dbBlocked = !string.IsNullOrWhiteSpace(dbEnv) &&
                             !string.Equals(dbEnv.Trim(), "0", StringComparison.OrdinalIgnoreCase) &&
                             !string.Equals(dbEnv.Trim(), "false", StringComparison.OrdinalIgnoreCase);

            status.DoubaoEnvValue = dbEnv;
            status.DoubaoState = dbBlocked ? UpdateBlockState.Disabled : UpdateBlockState.DefaultEnabled;
            status.DoubaoDetail = string.Format(
                "环境变量 {0}={1}",
                DoubaoEnvName,
                string.IsNullOrEmpty(dbEnv) ? "<未设置>" : dbEnv);

            return status;
        }

        public string DisableWorkBuddyAutoUpdate()
        {
            // 1) Set HKCU\Environment\WORKBUDDY_UPDATE_URL
            _registry.SetValueRaw(
                RegistryHiveKind.CurrentUser,
                RegistryViewKind.Registry64,
                EnvironmentSubKey,
                WorkBuddyEnvName,
                RegistryValueKindEx.String,
                RegistryValueSnapshot.EncodeUtf16String(WorkBuddyBlockedUrl));

            // 2) Update app-config.json preserving all existing keys + create backup if first edit
            string cfgPath = GetWorkBuddyAppConfigPath();
            Dictionary<string, object> obj = new Dictionary<string, object>(StringComparer.Ordinal);
            if (_fs.FileExists(cfgPath))
            {
                string existingText = _fs.ReadAllText(cfgPath);
                string bakPath = cfgPath + ".harnesscleaner.bak";
                if (!_fs.FileExists(bakPath))
                {
                    _fs.WriteAllTextAtomic(bakPath, existingText);
                }
                obj = StrictJson.ParseObject(existingText);
            }

            obj["startupForceAutoUpdate"] = false;
            _fs.WriteAllTextAtomic(cfgPath, StrictJson.Serialize(obj, indented: true));
            _shellNotifier.NotifyEnvironmentChanged();

            return "已禁用 WorkBuddy 自动更新（已设置 WORKBUDDY_UPDATE_URL 并将 app-config.json 的 startupForceAutoUpdate 设为 false）。请重启 WorkBuddy 使新环境变量生效。";
        }

        public string RestoreWorkBuddyAutoUpdate()
        {
            var existing = _registry.ReadValue(
                RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, EnvironmentSubKey, WorkBuddyEnvName);
            if (existing != null && existing.KeyExists && existing.ValueExists)
            {
                _registry.DeleteValue(
                    RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, EnvironmentSubKey, WorkBuddyEnvName);
            }

            string cfgPath = GetWorkBuddyAppConfigPath();
            if (_fs.FileExists(cfgPath))
            {
                var obj = StrictJson.ParseObject(_fs.ReadAllText(cfgPath));
                if (obj.Remove("startupForceAutoUpdate"))
                {
                    _fs.WriteAllTextAtomic(cfgPath, StrictJson.Serialize(obj, indented: true));
                }
            }

            _shellNotifier.NotifyEnvironmentChanged();
            return "已恢复 WorkBuddy 默认自动更新（已移除 WORKBUDDY_UPDATE_URL 并清除 app-config.json 中的 startupForceAutoUpdate 覆盖项）。";
        }

        public string DisableDoubaoAutoUpdate()
        {
            _registry.SetValueRaw(
                RegistryHiveKind.CurrentUser,
                RegistryViewKind.Registry64,
                EnvironmentSubKey,
                DoubaoEnvName,
                RegistryValueKindEx.String,
                RegistryValueSnapshot.EncodeUtf16String(DoubaoEnvBlockedValue));

            _shellNotifier.NotifyEnvironmentChanged();
            return "已设置用户环境变量 VULCAN_UPDATE_DISALLOW_AUTO_UPDATE=1 以禁用豆包自动更新。请完全退出并重启豆包使其生效。";
        }

        public string RestoreDoubaoAutoUpdate()
        {
            var existing = _registry.ReadValue(
                RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, EnvironmentSubKey, DoubaoEnvName);
            if (existing != null && existing.KeyExists && existing.ValueExists)
            {
                _registry.DeleteValue(
                    RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, EnvironmentSubKey, DoubaoEnvName);
            }

            _shellNotifier.NotifyEnvironmentChanged();
            return "已恢复豆包默认自动更新（已移除用户环境变量 VULCAN_UPDATE_DISALLOW_AUTO_UPDATE）。";
        }

        private string GetWorkBuddyAppConfigPath()
        {
            string wb = _env.GetEnvironmentVariable("WORKBUDDY_CONFIG_DIR");
            if (string.IsNullOrWhiteSpace(wb)) wb = _env.GetEnvironmentVariable("CODEBUDDY_CONFIG_DIR");
            string configDir = !string.IsNullOrWhiteSpace(wb)
                ? wb.Trim()
                : Path.Combine(_env.UserProfilePath ?? string.Empty, ".workbuddy");
            return Path.Combine(configDir, "app", "app-config.json");
        }
    }
}
