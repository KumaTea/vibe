using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Discovery;
using AppAssocGuard.Core.Json;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Rules
{
    public sealed class WorkBuddyAdapter : IProductAdapter
    {
        private static readonly DateTime UnixEpoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);

        private static readonly Regex MarkerNineSegmentRegex = new Regex(
            @"^(v\d+):(win32):([^:]+):([A-Za-z]:\\[^:]+|(?![A-Za-z]:\\)(?!\\)[^:]+):([A-Za-z]:\\[^:]+|(?![A-Za-z]:\\)(?!\\)[^:]+):([^:]+):(machine|user):(\d+):([^:]*)$",
            RegexOptions.Compiled);

        private static readonly Regex MarkerEightSegmentRegex = new Regex(
            @"^(v\d+):(win32):([^:]+):([A-Za-z]:\\[^:]+|(?![A-Za-z]:\\)(?!\\)[^:]+):([^:]+):(machine|user):(\d+):([^:]*)$",
            RegexOptions.Compiled);

        private static readonly Dictionary<string, string> KnownFamilyDisplayNames = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            { "WorkBuddy.doc", "WorkBuddy 文档 (doc/docx/wps)" },
            { "WorkBuddy.xls", "WorkBuddy 表格 (xls/xlsx/csv)" },
            { "WorkBuddy.ppt", "WorkBuddy 演示文稿 (ppt/pptx)" },
            { "WorkBuddy.pdf", "WorkBuddy PDF" },
            { "WorkBuddy.md", "WorkBuddy Markdown" },
            { "WorkBuddy.html", "WorkBuddy 网页 (html/mht/mhtml)" },
            { "WorkBuddy.txt", "WorkBuddy 文本 (txt)" },
            { "WorkBuddy.image", "WorkBuddy 图片 (jpg/png/svg/webp)" },
            { "WorkBuddy.audio", "WorkBuddy 音频 (mp3/wav/aac/m4a)" },
            { "WorkBuddy.xmind", "WorkBuddy 思维导图 (xmind)" }
        };

        public string ProductId => ProductIds.WorkBuddy;
        public string DisplayName => "WorkBuddy";
        public string[] TargetProcessNames => new[] { "WorkBuddy", "WorkBuddy-app" };

        public bool IsProgIdOwnedByProduct(string progId, ProductInstallInfo installInfo)
        {
            if (string.IsNullOrWhiteSpace(progId)) return false;
            return progId.StartsWith("WorkBuddy.", StringComparison.OrdinalIgnoreCase) &&
                   !string.Equals(progId, "WorkBuddy.Capabilities", StringComparison.OrdinalIgnoreCase);
        }

        public bool IsExecutableOwnedByProduct(string executablePath, ProductInstallInfo installInfo)
        {
            if (string.IsNullOrWhiteSpace(executablePath)) return false;
            if (installInfo != null && !string.IsNullOrEmpty(installInfo.InstallRoot))
            {
                if (OwnershipValidator.IsExecutableUnderInstallRoot(executablePath, installInfo.InstallRoot, "WorkBuddy.exe") ||
                    OwnershipValidator.IsExecutableUnderInstallRoot(executablePath, installInfo.InstallRoot, "WorkBuddy-app.exe"))
                {
                    return true;
                }
            }
            string file = Path.GetFileName(executablePath.Trim('"'));
            return string.Equals(file, "WorkBuddy.exe", StringComparison.OrdinalIgnoreCase) ||
                   string.Equals(file, "WorkBuddy-app.exe", StringComparison.OrdinalIgnoreCase);
        }

        public AdapterScanResult Scan(IRegistryStore registry, IFileSystem fs, IEnvironmentContext env)
        {
            var result = new AdapterScanResult();
            var install = DetectInstallation(registry, fs, env);
            result.InstallInfo = install;

            // Resolve Capabilities root from RegisteredApplications (default Software\Classes\WorkBuddy.Capabilities)
            string capabilitiesRoot = @"Software\Classes\WorkBuddy.Capabilities";
            var regAppSnap = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\RegisteredApplications", "WorkBuddy");
            string regAppCap = regAppSnap?.GetStringValueOrNull();
            if (!string.IsNullOrWhiteSpace(regAppCap))
            {
                capabilitiesRoot = regAppCap.Trim().Trim('\\');
            }

            string capFileAssocKey = capabilitiesRoot + @"\FileAssociations";
            string supportedTypesKey = @"Software\Classes\Applications\WorkBuddy.exe\SupportedTypes";

            // Collect all candidate (extension, progId) edges across Capabilities, OpenWithProgids, and SupportedTypes
            var edges = new Dictionary<string, EdgeAccumulator>(StringComparer.OrdinalIgnoreCase);

            // 1) Capabilities\FileAssociations
            foreach (string extName in RegistryReadHelper.GetMergedValueNames(registry, RegistryHiveKind.CurrentUser, capFileAssocKey))
            {
                if (!IsExtensionName(extName)) continue;
                var val = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, capFileAssocKey, extName);
                string progId = val?.GetStringValueOrNull();
                if (!IsProgIdOwnedByProduct(progId, install)) continue;
                GetOrCreateEdge(edges, extName, progId);
            }

            // 2) Scan Software\Classes\.ext\OpenWithProgids for WorkBuddy.* values
            foreach (string classSubKey in RegistryReadHelper.GetMergedSubKeyNames(registry, RegistryHiveKind.CurrentUser, @"Software\Classes"))
            {
                if (!IsExtensionName(classSubKey)) continue;
                string owpPath = @"Software\Classes\" + classSubKey + @"\OpenWithProgids";
                foreach (string valName in RegistryReadHelper.GetMergedValueNames(registry, RegistryHiveKind.CurrentUser, owpPath))
                {
                    if (!IsProgIdOwnedByProduct(valName, install)) continue;
                    GetOrCreateEdge(edges, classSubKey, valName);
                }

                // Check legacy direct extension default or Markdown_backup (report-only!)
                InspectLegacyExtensionState(registry, classSubKey, install, result.Findings);
            }

            // 3) Check SupportedTypes for any extension that wasn't already paired
            var supportedExtNames = new HashSet<string>(
                RegistryReadHelper.GetMergedValueNames(registry, RegistryHiveKind.CurrentUser, supportedTypesKey)
                    .Where(IsExtensionName),
                StringComparer.OrdinalIgnoreCase);

            // Build AssociationRoute objects with exact physical advertisements
            var extensionsWithSupportedTypesAttached = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var acc in edges.Values.OrderBy(e => e.ProgId, StringComparer.OrdinalIgnoreCase)
                                            .ThenBy(e => e.Extension, StringComparer.OrdinalIgnoreCase))
            {
                var route = BuildRoute(registry, install, capabilitiesRoot, capFileAssocKey, supportedTypesKey, acc, extensionsWithSupportedTypesAttached);
                if (route.Advertisements.Count > 0)
                {
                    result.Routes.Add(route);
                }
            }

            // If there is an orphan SupportedTypes entry whose OpenWithProgids & FileAssociations were already cleared:
            foreach (string orphanExt in supportedExtNames.OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
            {
                if (extensionsWithSupportedTypesAttached.Contains(orphanExt)) continue;
                var stAds = RegistryReadHelper.ReadAdvertisementBothViews(
                    registry, RegistryHiveKind.CurrentUser, supportedTypesKey, orphanExt, AdvertisementSlotKind.SupportedTypes);
                if (stAds.Count == 0) continue;

                var appCmdSnap = RegistryReadHelper.ReadFirstExistingValue(
                    registry, RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\WorkBuddy.exe\shell\open\command", string.Empty);
                string appCmd = appCmdSnap?.GetStringValueOrNull();
                string appExe = OwnershipValidator.ExtractExecutableFromCommand(appCmd);
                bool verified = VerifyOwnership(install, appExe, out string reason);

                result.Routes.Add(new AssociationRoute
                {
                    RouteId = ProductId + "|" + orphanExt.ToLowerInvariant() + "|WorkBuddy.SupportedTypes",
                    ProductId = ProductId,
                    ProductDisplayName = DisplayName,
                    GroupId = "workbuddy.supportedtypes",
                    GroupDisplayName = "WorkBuddy SupportedTypes 残余项",
                    PreselectedByDefault = true,
                    Extension = orphanExt.ToLowerInvariant(),
                    ProgId = "WorkBuddy.SupportedTypes",
                    CapabilitiesRoot = capabilitiesRoot,
                    CommandLine = appCmd,
                    ResolvedExecutable = appExe,
                    OwnershipVerified = verified,
                    OwnershipReason = reason,
                    RetriggerNote = "保持现有匹配的 officeFileAssociationsRepairMarker 不变即可防止同版本重启重写。",
                    Advertisements = stAds
                });
            }

            // Read-only diagnostics
            result.WorkBuddyMarker = InspectRepairMarker(registry, fs, env, install, result.Routes);
            InspectReadOnlyDiagnostics(registry, fs, env, install, result.Findings);

            return result;
        }

        private AssociationRoute BuildRoute(
            IRegistryStore registry,
            ProductInstallInfo install,
            string capabilitiesRoot,
            string capFileAssocKey,
            string supportedTypesKey,
            EdgeAccumulator acc,
            HashSet<string> extensionsWithSupportedTypesAttached)
        {
            string ext = acc.Extension;
            string progId = acc.ProgId;

            string cmdPath = @"Software\Classes\" + progId + @"\shell\open\command";
            var cmdSnap = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, cmdPath, string.Empty);
            string cmdLine = cmdSnap?.GetStringValueOrNull();
            string resolvedExe = OwnershipValidator.ExtractExecutableFromCommand(cmdLine);

            // Fallback to Applications\WorkBuddy.exe command if ProgID command absent
            if (string.IsNullOrEmpty(resolvedExe))
            {
                var appCmdSnap = RegistryReadHelper.ReadFirstExistingValue(
                    registry, RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\WorkBuddy.exe\shell\open\command", string.Empty);
                string appCmd = appCmdSnap?.GetStringValueOrNull();
                if (!string.IsNullOrEmpty(appCmd))
                {
                    cmdLine = appCmd;
                    resolvedExe = OwnershipValidator.ExtractExecutableFromCommand(appCmd);
                }
            }

            bool verified = VerifyOwnership(install, resolvedExe, out string reason);

            var ads = new List<PhysicalAdvertisement>();

            // Slot 1: OpenWithProgids
            string owpKey = @"Software\Classes\" + ext + @"\OpenWithProgids";
            ads.AddRange(RegistryReadHelper.ReadAdvertisementBothViews(
                registry, RegistryHiveKind.CurrentUser, owpKey, progId, AdvertisementSlotKind.OpenWithProgids));

            // Slot 2: SupportedTypes (attach once per extension)
            if (extensionsWithSupportedTypesAttached.Add(ext))
            {
                ads.AddRange(RegistryReadHelper.ReadAdvertisementBothViews(
                    registry, RegistryHiveKind.CurrentUser, supportedTypesKey, ext, AdvertisementSlotKind.SupportedTypes));
            }

            // Slot 3: Capabilities\FileAssociations (only if value points to this ProgID)
            var capAds = RegistryReadHelper.ReadAdvertisementBothViews(
                registry, RegistryHiveKind.CurrentUser, capFileAssocKey, ext, AdvertisementSlotKind.CapabilitiesFileAssociations);
            foreach (var ad in capAds)
            {
                string targetProgId = ad.Snapshot.GetStringValueOrNull();
                if (string.Equals(targetProgId, progId, StringComparison.OrdinalIgnoreCase))
                {
                    ads.Add(ad);
                }
            }

            string groupDisplay = KnownFamilyDisplayNames.TryGetValue(progId, out string label)
                ? label
                : ("WorkBuddy (" + progId + ")");

            return new AssociationRoute
            {
                RouteId = ProductId + "|" + ext.ToLowerInvariant() + "|" + progId,
                ProductId = ProductId,
                ProductDisplayName = DisplayName,
                GroupId = "workbuddy." + progId.ToLowerInvariant(),
                GroupDisplayName = groupDisplay,
                PreselectedByDefault = true,
                Extension = ext.ToLowerInvariant(),
                ProgId = progId,
                CapabilitiesRoot = capabilitiesRoot,
                CommandLine = cmdLine,
                ResolvedExecutable = resolvedExe,
                OwnershipVerified = verified,
                OwnershipReason = reason,
                RetriggerNote = "保留 settings.json 中匹配的 officeFileAssociationsRepairMarker，同版本重启不会重写；升级版本后请先启动一次再清理。",
                Advertisements = ads
            };
        }

        private ProductInstallInfo DetectInstallation(IRegistryStore registry, IFileSystem fs, IEnvironmentContext env)
        {
            var info = new ProductInstallInfo
            {
                ProductId = ProductId,
                DisplayName = DisplayName,
                IsInstalled = false
            };

            string configDir = ResolveConfigDir(env);
            info.UserDataDir = configDir;

            // Candidate executable paths from registry commands
            var candidateExes = new List<string>();
            string[] commandKeys = new[]
            {
                @"Software\Classes\Applications\WorkBuddy.exe\shell\open\command",
                @"Software\Classes\workbuddy\shell\open\command",
                @"Software\Classes\buddy-app\shell\open\command",
                @"Software\Classes\WorkBuddy.doc\shell\open\command"
            };

            foreach (string key in commandKeys)
            {
                var snap = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, key, string.Empty);
                string exe = OwnershipValidator.ExtractExecutableFromCommand(snap?.GetStringValueOrNull());
                if (!string.IsNullOrEmpty(exe)) candidateExes.Add(exe);
            }

            // Also check Uninstall DisplayIcon / InstallLocation as fallback
            foreach (string sub in RegistryReadHelper.GetMergedSubKeyNames(
                registry, RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\Uninstall"))
            {
                string uKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\" + sub;
                string disp = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, uKey, "DisplayName")?.GetStringValueOrNull();
                if (disp != null && disp.IndexOf("WorkBuddy", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    string loc = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, uKey, "InstallLocation")?.GetStringValueOrNull();
                    if (!string.IsNullOrEmpty(loc))
                    {
                        candidateExes.Add(Path.Combine(loc.Trim('"'), "WorkBuddy.exe"));
                    }
                    string uninst = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, uKey, "DisplayIcon")?.GetStringValueOrNull();
                    if (!string.IsNullOrEmpty(uninst))
                    {
                        string iconExe = uninst.Split(',')[0].Trim().Trim('"');
                        candidateExes.Add(iconExe);
                    }
                }
            }

            foreach (string rawExe in candidateExes)
            {
                string normExe = OwnershipValidator.NormalizePath(rawExe);
                if (string.IsNullOrEmpty(normExe)) continue;
                if (!fs.FileExists(normExe)) continue;

                string dir = Path.GetDirectoryName(normExe);
                if (string.IsNullOrEmpty(dir)) continue;

                // If pointing into versions\<ver>\WorkBuddy-app.exe, walk up to install root
                string root = dir;
                if (string.Equals(Path.GetFileName(normExe), "WorkBuddy-app.exe", StringComparison.OrdinalIgnoreCase))
                {
                    string parent1 = Path.GetDirectoryName(dir);
                    string parent2 = parent1 != null ? Path.GetDirectoryName(parent1) : null;
                    if (parent2 != null && fs.FileExists(Path.Combine(parent2, "WorkBuddy.exe")))
                    {
                        root = parent2;
                        normExe = Path.Combine(root, "WorkBuddy.exe");
                    }
                }

                info.InstallRoot = root;
                info.ExecutablePath = normExe;
                info.IconSourcePath = normExe;
                info.IsInstalled = true;

                DateTime? mtimeUtc = fs.GetLastWriteTimeUtc(normExe);
                if (mtimeUtc.HasValue)
                {
                    info.ExecutableMtimeMs = (long)Math.Floor((mtimeUtc.Value - UnixEpoch).TotalMilliseconds);
                }

                // Read activation.record for active version (more accurate than Uninstall DisplayVersion)
                string activationPath = Path.Combine(root, "activation.record");
                if (fs.FileExists(activationPath))
                {
                    try
                    {
                        string recordText = fs.ReadAllText(activationPath);
                        string parsedVer = ParseActivationRecordVersion(recordText);
                        if (!string.IsNullOrEmpty(parsedVer))
                        {
                            info.ActiveVersion = parsedVer;
                            info.DetectionNotes.Add("activation.record 激活版本: " + parsedVer);
                        }
                    }
                    catch (Exception ex)
                    {
                        info.DetectionNotes.Add("读取 activation.record 失败: " + ex.Message);
                    }
                }

                if (!string.IsNullOrEmpty(info.ActiveVersion))
                {
                    string asarPath = Path.Combine(root, "versions", info.ActiveVersion, "resources", "app.asar");
                    if (fs.FileExists(asarPath))
                    {
                        info.DetectionNotes.Add("版本化布局 app.asar 存在: versions\\" + info.ActiveVersion);
                    }
                }
                else
                {
                    string legacyAsar = Path.Combine(root, "resources", "app.asar");
                    if (fs.FileExists(legacyAsar))
                    {
                        info.DetectionNotes.Add("旧版布局 resources\\app.asar 存在");
                    }
                }

                break;
            }

            return info;
        }

        public static string ParseActivationRecordVersion(string recordText)
        {
            if (string.IsNullOrWhiteSpace(recordText)) return null;
            string[] lines = recordText.Replace("\r\n", "\n").Split(new[] { '\n' }, StringSplitOptions.RemoveEmptyEntries);
            // Format: WB-ACTIVATION-1 / 5 / healthy / 5.13.2 / - / 0
            if (lines.Length >= 4 && lines[0].Trim().StartsWith("WB-ACTIVATION-", StringComparison.OrdinalIgnoreCase))
            {
                return lines[3].Trim();
            }
            // Fallback: match semver line
            foreach (string line in lines)
            {
                string trimmed = line.Trim();
                if (Regex.IsMatch(trimmed, @"^\d+\.\d+\.\d+"))
                {
                    return trimmed;
                }
            }
            return null;
        }

        private WorkBuddyMarkerInfo InspectRepairMarker(
            IRegistryStore registry,
            IFileSystem fs,
            IEnvironmentContext env,
            ProductInstallInfo install,
            List<AssociationRoute> routes)
        {
            string configDir = install.UserDataDir ?? ResolveConfigDir(env);
            string settingsPath = Path.Combine(configDir, "settings.json");

            var markerInfo = new WorkBuddyMarkerInfo
            {
                SettingsPath = settingsPath,
                Status = install.IsInstalled ? MarkerMatchStatus.Missing : MarkerMatchStatus.NotApplicable
            };

            if (!fs.FileExists(settingsPath))
            {
                if (install.IsInstalled)
                {
                    markerInfo.Advice = "未找到 WorkBuddy settings.json；请先正常启动一次 WorkBuddy 使其写入版本 marker，退出后再清理。";
                }
                return markerInfo;
            }

            try
            {
                string json = fs.ReadAllText(settingsPath);
                var obj = StrictJson.ParseObject(json);

                markerInfo.HasRepairRetry = obj.ContainsKey("officeFileAssociationsRepairRetry") && obj["officeFileAssociationsRepairRetry"] != null;
                if (obj.TryGetValue("officeMarkdownDefaultClaimAttempted", out object mdClaim) && mdClaim is bool b)
                {
                    markerInfo.MarkdownDefaultClaimAttempted = b;
                }
                markerInfo.HasFallbackClaims = obj.ContainsKey("windowsDefaultOpenFallbackClaims") && obj["windowsDefaultOpenFallbackClaims"] != null;

                string raw = StrictJson.GetString(obj, "officeFileAssociationsRepairMarker");
                markerInfo.RawMarker = raw;

                if (string.IsNullOrWhiteSpace(raw))
                {
                    markerInfo.Status = MarkerMatchStatus.Missing;
                    markerInfo.Advice = "settings.json 中缺少 officeFileAssociationsRepairMarker。本工具绝不伪造 marker；请先启动一次 WorkBuddy 让其自行写入，退出后再清理。";
                    return markerInfo;
                }

                ParseAndValidateMarker(raw, registry, install, routes, markerInfo);
            }
            catch (Exception ex)
            {
                markerInfo.Status = MarkerMatchStatus.InvalidFormat;
                markerInfo.MismatchReasons.Add("解析 settings.json 失败: " + ex.Message);
                markerInfo.Advice = "settings.json 无法解析，未做任何修改。";
            }

            return markerInfo;
        }

        public static void ParseAndValidateMarker(
            string raw,
            IRegistryStore registry,
            ProductInstallInfo install,
            List<AssociationRoute> routes,
            WorkBuddyMarkerInfo markerInfo)
        {
            Match m9 = MarkerNineSegmentRegex.Match(raw);
            if (m9.Success)
            {
                markerInfo.SegmentCount = 9;
                markerInfo.SchemaPrefix = m9.Groups[1].Value;
                markerInfo.Platform = m9.Groups[2].Value;
                markerInfo.MarkerAppVersion = m9.Groups[3].Value;
                markerInfo.MarkerExecutablePath = m9.Groups[4].Value;
                markerInfo.MarkerIconRoot = m9.Groups[5].Value;
                markerInfo.MarkerRegisteredAppName = m9.Groups[6].Value;
                markerInfo.MarkerScope = m9.Groups[7].Value;
                markerInfo.MarkerInstallMtime = m9.Groups[8].Value;
                string extCsv = m9.Groups[9].Value;
                if (!string.IsNullOrWhiteSpace(extCsv))
                {
                    markerInfo.MarkerExtensions.AddRange(
                        extCsv.Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries).Select(s => s.Trim().ToLowerInvariant()));
                }
            }
            else
            {
                Match m8 = MarkerEightSegmentRegex.Match(raw);
                if (m8.Success)
                {
                    markerInfo.SegmentCount = 8;
                    markerInfo.SchemaPrefix = m8.Groups[1].Value;
                    markerInfo.Platform = m8.Groups[2].Value;
                    markerInfo.MarkerAppVersion = m8.Groups[3].Value;
                    markerInfo.MarkerExecutablePath = m8.Groups[4].Value;
                    markerInfo.MarkerRegisteredAppName = m8.Groups[5].Value;
                    markerInfo.MarkerScope = m8.Groups[6].Value;
                    markerInfo.MarkerInstallMtime = m8.Groups[7].Value;
                    string extCsv = m8.Groups[8].Value;
                    if (!string.IsNullOrWhiteSpace(extCsv))
                    {
                        markerInfo.MarkerExtensions.AddRange(
                            extCsv.Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries).Select(s => s.Trim().ToLowerInvariant()));
                    }
                    markerInfo.MismatchReasons.Add("检测到旧版 8 段 marker 格式（缺少 windowsIconRoot，5.13.2+ 使用 9 段 v10 格式）。");
                }
                else
                {
                    markerInfo.Status = MarkerMatchStatus.InvalidFormat;
                    markerInfo.MismatchReasons.Add("marker 格式无法识别（既非 9 段也非 8 段格式）。");
                    markerInfo.Advice = "检测到未知版本的 marker 格式；本工具保持只读不伪造。升级后请先正常启动一次 WorkBuddy 让其写好新版本 marker，退出后再运行本工具清理。";
                    return;
                }
            }

            if (install != null && install.IsInstalled)
            {
                if (!string.IsNullOrEmpty(install.ActiveVersion) &&
                    !string.Equals(markerInfo.MarkerAppVersion, install.ActiveVersion, StringComparison.OrdinalIgnoreCase))
                {
                    markerInfo.MismatchReasons.Add(
                        "版本失配：marker=" + markerInfo.MarkerAppVersion + "，当前 activation.record=" + install.ActiveVersion);
                }

                if (!string.IsNullOrEmpty(install.ExecutablePath) &&
                    !string.Equals(
                        OwnershipValidator.NormalizePath(markerInfo.MarkerExecutablePath),
                        OwnershipValidator.NormalizePath(install.ExecutablePath),
                        StringComparison.OrdinalIgnoreCase))
                {
                    markerInfo.MismatchReasons.Add(
                        "启动器路径失配：marker=" + markerInfo.MarkerExecutablePath + "，当前=" + install.ExecutablePath);
                }

                if (!string.IsNullOrEmpty(install.InstallRoot) && !string.IsNullOrEmpty(install.ActiveVersion) &&
                    !string.IsNullOrEmpty(markerInfo.MarkerIconRoot))
                {
                    string expectedIconRoot = OwnershipValidator.NormalizePath(Path.Combine(install.InstallRoot, "versions", install.ActiveVersion));
                    string actualIconRoot = OwnershipValidator.NormalizePath(markerInfo.MarkerIconRoot);
                    if (!string.Equals(expectedIconRoot, actualIconRoot, StringComparison.OrdinalIgnoreCase))
                    {
                        markerInfo.MismatchReasons.Add(
                            "图标根目录失配：marker=" + markerInfo.MarkerIconRoot + "，预期=" + expectedIconRoot);
                    }
                }

                if (install.ExecutableMtimeMs.HasValue && long.TryParse(markerInfo.MarkerInstallMtime, out long markerMtime))
                {
                    // Allow <= 2000ms NTFS/JS float rounding tolerance
                    if (Math.Abs(markerMtime - install.ExecutableMtimeMs.Value) > 2000)
                    {
                        markerInfo.MismatchReasons.Add(
                            "WorkBuddy.exe 时间戳失配：marker=" + markerMtime + "，磁盘=" + install.ExecutableMtimeMs.Value);
                    }
                }

                bool hasHklmReg = RegistryReadHelper.ReadFirstExistingValue(
                    registry, RegistryHiveKind.LocalMachine, @"Software\RegisteredApplications", "WorkBuddy")?.ValueExists == true;
                string expectedScope = hasHklmReg ? "machine" : "user";
                if (!string.Equals(markerInfo.MarkerScope, expectedScope, StringComparison.OrdinalIgnoreCase))
                {
                    markerInfo.MismatchReasons.Add(
                        "注册范围失配：marker=" + markerInfo.MarkerScope + "，当前预期=" + expectedScope);
                }
            }

            if (markerInfo.MismatchReasons.Count == 0)
            {
                markerInfo.Status = MarkerMatchStatus.Matched;
                markerInfo.Advice = "marker 与当前安装完全匹配（清理后保留该 marker，同版本重启 WorkBuddy 将返回 skipped-current 不重写关联）。";
            }
            else
            {
                markerInfo.Status = MarkerMatchStatus.Mismatch;
                markerInfo.Advice = "marker 与当前版本或磁盘状态存在失配。本工具绝不伪造 marker；升级后请先正常启动一次 WorkBuddy 让其写好新版本 marker，退出后再运行本工具清理。";
            }
        }

        private void InspectLegacyExtensionState(
            IRegistryStore registry,
            string ext,
            ProductInstallInfo install,
            List<DiagnosticFinding> findings)
        {
            string extKey = @"Software\Classes\" + ext;
            var defVal = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, extKey, string.Empty);
            string defStr = defVal?.GetStringValueOrNull();
            if (!string.IsNullOrEmpty(defStr) && IsProgIdOwnedByProduct(defStr, install))
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "Legacy",
                    ProductId = ProductId,
                    Severity = "Warning",
                    Title = "检测到直接扩展名默认值指向 WorkBuddy（只读报告）",
                    Location = @"HKCU\" + extKey + " (Default)",
                    Detail = "当前默认值=" + defStr + "。首版安全清理不自动修改直接扩展名默认值，请确认默认应用设置。"
                });
            }

            if (string.Equals(ext, ".md", StringComparison.OrdinalIgnoreCase))
            {
                var backupVal = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, extKey, "Markdown_backup");
                if (backupVal != null && backupVal.ValueExists)
                {
                    findings.Add(new DiagnosticFinding
                    {
                        Category = "Legacy",
                        ProductId = ProductId,
                        Severity = "Warning",
                        Title = "检测到历史遗留字段 Markdown_backup（只读报告）",
                        Location = @"HKCU\Software\Classes\.md\Markdown_backup",
                        Detail = "值=" + backupVal.DisplayValue + "（WorkBuddy 5.8–5.11.x 历史遗留，首版仅报告不自动修改）。"
                    });
                }
            }
        }

        private void InspectReadOnlyDiagnostics(
            IRegistryStore registry,
            IFileSystem fs,
            IEnvironmentContext env,
            ProductInstallInfo install,
            List<DiagnosticFinding> findings)
        {
            // 1) Update config (read-only! Never modify!)
            string configDir = install.UserDataDir ?? ResolveConfigDir(env);
            string appConfigPath = Path.Combine(configDir, "app", "app-config.json");
            if (fs.FileExists(appConfigPath))
            {
                try
                {
                    var cfg = StrictJson.ParseObject(fs.ReadAllText(appConfigPath));
                    string forceAuto = cfg.TryGetValue("startupForceAutoUpdate", out object val) && val != null
                        ? val.ToString()
                        : "未显式配置（沿用产品默认）";
                    findings.Add(new DiagnosticFinding
                    {
                        Category = "UpdateStatus",
                        ProductId = ProductId,
                        Severity = "Info",
                        Title = "WorkBuddy 自动更新状态（默认保留，不干预）",
                        Location = appConfigPath,
                        Detail = "startupForceAutoUpdate=" + forceAuto
                    });
                }
                catch
                {
                    findings.Add(new DiagnosticFinding
                    {
                        Category = "UpdateStatus",
                        ProductId = ProductId,
                        Severity = "Info",
                        Title = "WorkBuddy app-config.json 存在（只读未修改）",
                        Location = appConfigPath,
                        Detail = "自动更新策略默认完全保留。"
                    });
                }
            }
            else if (install.IsInstalled)
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "UpdateStatus",
                    ProductId = ProductId,
                    Severity = "Info",
                    Title = "WorkBuddy 自动更新状态（默认保留，不干预）",
                    Location = appConfigPath,
                    Detail = "app-config.json 不存在，沿用默认自动更新行为；清理流程不触碰更新开关或缓存。"
                });
            }

            // 2) WorkBuddyShareTarget MSIX status (read-only via HKCU AppModel registry + disk check)
            string msixDiskPath = !string.IsNullOrEmpty(install.InstallRoot)
                ? Path.Combine(install.InstallRoot, "WorkBuddyShareTarget.msix")
                : null;
            bool msixFilePresent = !string.IsNullOrEmpty(msixDiskPath) && fs.FileExists(msixDiskPath);
            string registeredSharePkg = FindRegisteredShareTargetPackage(registry);
            if (msixFilePresent || !string.IsNullOrEmpty(registeredSharePkg))
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "ShareTarget",
                    ProductId = ProductId,
                    Severity = "Info",
                    Title = "WorkBuddyShareTarget MSIX 分享目标状态（仅展示，不自动卸载）",
                    Location = registeredSharePkg ?? msixDiskPath,
                    Detail = (!string.IsNullOrEmpty(registeredSharePkg)
                        ? "已注册 MSIX 包: " + registeredSharePkg
                        : "当前用户注册表未见已注册包") +
                        (msixFilePresent ? "；安装目录存在 WorkBuddyShareTarget.msix（启动时具自愈能力）。" : "。")
                });
            }

            // 3) HKLM read-only check
            var hklmReg = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.LocalMachine, @"Software\RegisteredApplications", "WorkBuddy");
            if (hklmReg != null && hklmReg.ValueExists)
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "HKLM",
                    ProductId = ProductId,
                    Severity = "Warning",
                    Title = "检测到 HKLM WorkBuddy 注册项（首版仅只读报告）",
                    Location = @"HKLM\Software\RegisteredApplications\WorkBuddy",
                    Detail = "值=" + hklmReg.DisplayValue
                });
            }

            // 4) Protected anchors verification
            if (RegistryReadHelper.KeyExistsAnyView(registry, RegistryHiveKind.CurrentUser, @"Software\Classes\workbuddy") ||
                RegistryReadHelper.KeyExistsAnyView(registry, RegistryHiveKind.CurrentUser, @"Software\Classes\buddy-app"))
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "ProtectedAnchor",
                    ProductId = ProductId,
                    Severity = "Protected",
                    Title = "已保护 WorkBuddy 私有协议（workbuddy:// / buddy-app://）",
                    Location = @"HKCU\Software\Classes\{workbuddy, buddy-app}",
                    Detail = "受硬编码 Denylist 保护，清理过程绝不触碰。"
                });
            }

            var noOpenWith = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\WorkBuddy.exe", "NoOpenWith");
            if (noOpenWith != null && noOpenWith.ValueExists)
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "ProtectedAnchor",
                    ProductId = ProductId,
                    Severity = "Protected",
                    Title = "已保护 Applications\\WorkBuddy.exe\\NoOpenWith",
                    Location = @"HKCU\Software\Classes\Applications\WorkBuddy.exe\NoOpenWith",
                    Detail = "保留 NoOpenWith=\"\" 可避免裸 WorkBuddy.exe 重新出现在打开方式列表。"
                });
            }

            if (RegistryReadHelper.KeyExistsAnyView(registry, RegistryHiveKind.LocalMachine, @"SYSTEM\CurrentControlSet\Services\WbXdeskSvc"))
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "ProtectedAnchor",
                    ProductId = ProductId,
                    Severity = "Protected",
                    Title = "已保护 WorkBuddy 远程服务 WbXdeskSvc",
                    Location = @"HKLM\SYSTEM\CurrentControlSet\Services\WbXdeskSvc",
                    Detail = "受保护依赖，清理过程绝不停止或修改。"
                });
            }
        }

        private static string FindRegisteredShareTargetPackage(IRegistryStore registry)
        {
            string[] roots = new[]
            {
                @"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages",
                @"Software\Classes\ActivatableClasses\Package"
            };
            foreach (string root in roots)
            {
                foreach (string sub in RegistryReadHelper.GetMergedSubKeyNames(registry, RegistryHiveKind.CurrentUser, root))
                {
                    if (sub.IndexOf("WorkBuddyShareTarget", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        return sub;
                    }
                }
            }
            return null;
        }

        private static bool VerifyOwnership(ProductInstallInfo install, string resolvedExe, out string reason)
        {
            if (install == null || !install.IsInstalled || string.IsNullOrEmpty(install.InstallRoot))
            {
                reason = "未检测到磁盘上有效的 WorkBuddy 安装目录，归属未验证（仅只读报告）。";
                return false;
            }
            if (string.IsNullOrEmpty(resolvedExe))
            {
                reason = "未找到对应的 shell\\open\\command 可执行路径，归属未验证。";
                return false;
            }
            if (!OwnershipValidator.IsExecutableUnderInstallRoot(resolvedExe, install.InstallRoot, "WorkBuddy.exe"))
            {
                reason = "命令目标 '" + resolvedExe + "' 不在已验证安装目录 '" + install.InstallRoot + "' 下，拒绝清理。";
                return false;
            }
            reason = "已验证指向安装目录内主程序: " + resolvedExe;
            return true;
        }

        private static string ResolveConfigDir(IEnvironmentContext env)
        {
            string wb = env.GetEnvironmentVariable("WORKBUDDY_CONFIG_DIR");
            if (!string.IsNullOrWhiteSpace(wb)) return wb.Trim();
            string cb = env.GetEnvironmentVariable("CODEBUDDY_CONFIG_DIR");
            if (!string.IsNullOrWhiteSpace(cb)) return cb.Trim();
            return Path.Combine(env.UserProfilePath ?? string.Empty, ".workbuddy");
        }

        private static bool IsExtensionName(string name)
        {
            return !string.IsNullOrEmpty(name) && name.Length >= 2 && name[0] == '.' && name.IndexOf('\\') < 0;
        }

        private static void GetOrCreateEdge(Dictionary<string, EdgeAccumulator> map, string ext, string progId)
        {
            string normExt = ext.ToLowerInvariant();
            string key = normExt + "|" + progId;
            if (!map.ContainsKey(key))
            {
                map[key] = new EdgeAccumulator { Extension = normExt, ProgId = progId };
            }
        }

        private sealed class EdgeAccumulator
        {
            public string Extension { get; set; }
            public string ProgId { get; set; }
        }
    }
}
