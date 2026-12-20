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
    public sealed class DoubaoAdapter : IProductAdapter
    {
        private static readonly Regex BrowserRegisteredAppRegex = new Regex(
            @"^Doubao\.([A-Za-z0-9]{16,40})$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex BrowserProgIdRegex = new Regex(
            @"^Doubao(HTM|PDF)\.([A-Za-z0-9]{16,40})$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        private static readonly Regex DocProgIdRegex = new Regex(
            @"^Doubao\.[A-Za-z0-9]+_$",
            RegexOptions.IgnoreCase | RegexOptions.Compiled);

        public const string GroupDocsId = "doubao.docs";
        public const string GroupImageId = "doubao.image";
        public const string GroupBrowserId = "doubao.browser";

        public string ProductId => ProductIds.Doubao;
        public string DisplayName => "豆包";
        public string[] TargetProcessNames => new[] { "Doubao" };

        public bool IsProgIdOwnedByProduct(string progId, ProductInstallInfo installInfo)
        {
            if (string.IsNullOrWhiteSpace(progId)) return false;
            if (string.Equals(progId, "Doubao.Image", StringComparison.OrdinalIgnoreCase)) return true;
            if (DocProgIdRegex.IsMatch(progId)) return true;
            if (BrowserProgIdRegex.IsMatch(progId)) return true;
            return false;
        }

        public bool IsExecutableOwnedByProduct(string executablePath, ProductInstallInfo installInfo)
        {
            if (string.IsNullOrWhiteSpace(executablePath)) return false;
            if (installInfo != null && !string.IsNullOrEmpty(installInfo.InstallRoot))
            {
                if (OwnershipValidator.IsExecutableUnderInstallRoot(executablePath, installInfo.InstallRoot, "Doubao.exe"))
                {
                    return true;
                }
            }
            string file = Path.GetFileName(executablePath.Trim('"'));
            return string.Equals(file, "Doubao.exe", StringComparison.OrdinalIgnoreCase);
        }

        public AdapterScanResult Scan(IRegistryStore registry, IFileSystem fs, IEnvironmentContext env)
        {
            var result = new AdapterScanResult();
            var install = DetectInstallation(registry, fs, env);
            result.InstallInfo = install;

            // Dynamically discover browser suffix(es) from RegisteredApplications & StartMenuInternet — NEVER hardcode!
            var browserSuffixes = DiscoverBrowserSuffixes(registry);
            if (browserSuffixes.Count > 0)
            {
                install.DynamicBrowserSuffix = browserSuffixes[0];
                install.DetectionNotes.Add("动态发现浏览器后缀: " + string.Join(", ", browserSuffixes));
            }

            var edges = new Dictionary<string, DoubaoEdgeAccumulator>(StringComparer.OrdinalIgnoreCase);

            // 1) Group 1 & Group 2: AppProtocolHandlers (Doubao.Word_, Excel_, CSV_, PPT_, Markdown_, Html_, Doubao.Image)
            var handlerSubKeys = RegistryReadHelper.GetMergedSubKeyNames(
                registry, RegistryHiveKind.CurrentUser, @"Software\Doubao\AppProtocolHandlers");

            foreach (string handlerName in handlerSubKeys)
            {
                if (!IsProgIdOwnedByProduct(handlerName, install)) continue;
                string capRoot = @"Software\Doubao\AppProtocolHandlers\" + handlerName + @"\Capabilities";
                string fileAssocKey = capRoot + @"\FileAssociations";
                foreach (string extName in RegistryReadHelper.GetMergedValueNames(registry, RegistryHiveKind.CurrentUser, fileAssocKey))
                {
                    if (!IsExtensionName(extName)) continue;
                    string targetProg = RegistryReadHelper.ReadFirstExistingValue(
                        registry, RegistryHiveKind.CurrentUser, fileAssocKey, extName)?.GetStringValueOrNull();
                    string progId = !string.IsNullOrEmpty(targetProg) ? targetProg : handlerName;
                    AddEdge(edges, extName, progId, capRoot);
                }
            }

            // 2) Group 3: Browser FileAssociations under StartMenuInternet\Doubao.<SUFFIX>\Capabilities\FileAssociations
            foreach (string suffix in browserSuffixes)
            {
                string capRoot = @"Software\Clients\StartMenuInternet\Doubao." + suffix + @"\Capabilities";
                string fileAssocKey = capRoot + @"\FileAssociations";
                foreach (string extName in RegistryReadHelper.GetMergedValueNames(registry, RegistryHiveKind.CurrentUser, fileAssocKey))
                {
                    if (!IsExtensionName(extName)) continue;
                    string targetProg = RegistryReadHelper.ReadFirstExistingValue(
                        registry, RegistryHiveKind.CurrentUser, fileAssocKey, extName)?.GetStringValueOrNull();
                    if (!IsProgIdOwnedByProduct(targetProg, install)) continue;
                    AddEdge(edges, extName, targetProg, capRoot);
                }
            }

            // 3) Scan HKCU\Software\Classes\.ext\OpenWithProgids for any Doubao file ProgIDs
            foreach (string classSubKey in RegistryReadHelper.GetMergedSubKeyNames(registry, RegistryHiveKind.CurrentUser, @"Software\Classes"))
            {
                if (!IsExtensionName(classSubKey)) continue;
                string owpPath = @"Software\Classes\" + classSubKey + @"\OpenWithProgids";
                foreach (string valName in RegistryReadHelper.GetMergedValueNames(registry, RegistryHiveKind.CurrentUser, owpPath))
                {
                    if (!IsProgIdOwnedByProduct(valName, install)) continue;
                    string inferredCap = InferCapabilitiesRoot(valName, browserSuffixes);
                    AddEdge(edges, classSubKey, valName, inferredCap);
                }

                // Legacy direct extension default check (report-only!)
                var defVal = RegistryReadHelper.ReadFirstExistingValue(
                    registry, RegistryHiveKind.CurrentUser, @"Software\Classes\" + classSubKey, string.Empty);
                string defStr = defVal?.GetStringValueOrNull();
                if (!string.IsNullOrEmpty(defStr) && IsProgIdOwnedByProduct(defStr, install))
                {
                    result.Findings.Add(new DiagnosticFinding
                    {
                        Category = "Legacy",
                        ProductId = ProductId,
                        Severity = "Warning",
                        Title = "检测到直接扩展名默认值指向豆包（只读报告）",
                        Location = @"HKCU\Software\Classes\" + classSubKey + " (Default)",
                        Detail = "当前默认值=" + defStr + "。首版安全清理不自动修改直接扩展名默认值。"
                    });
                }
            }

            // Build AssociationRoute objects
            foreach (var acc in edges.Values
                .OrderBy(e => GetGroupOrder(e.ProgId))
                .ThenBy(e => e.ProgId, StringComparer.OrdinalIgnoreCase)
                .ThenBy(e => e.Extension, StringComparer.OrdinalIgnoreCase))
            {
                var route = BuildRoute(registry, install, acc);
                if (route.Advertisements.Count > 0)
                {
                    result.Routes.Add(route);
                }
            }

            // Read-only diagnostics
            InspectReadOnlyDiagnostics(registry, fs, env, install, browserSuffixes, result.Findings);

            return result;
        }

        private AssociationRoute BuildRoute(
            IRegistryStore registry,
            ProductInstallInfo install,
            DoubaoEdgeAccumulator acc)
        {
            string ext = acc.Extension;
            string progId = acc.ProgId;
            string capRoot = acc.CapabilitiesRoot;

            string cmdPath = @"Software\Classes\" + progId + @"\shell\open\command";
            var cmdSnap = RegistryReadHelper.ReadFirstExistingValue(registry, RegistryHiveKind.CurrentUser, cmdPath, string.Empty);
            string cmdLine = cmdSnap?.GetStringValueOrNull();
            string resolvedExe = OwnershipValidator.ExtractExecutableFromCommand(cmdLine);

            bool verified = VerifyOwnership(install, resolvedExe, out string reason);

            var ads = new List<PhysicalAdvertisement>();

            // Slot 1: OpenWithProgids
            string owpKey = @"Software\Classes\" + ext + @"\OpenWithProgids";
            ads.AddRange(RegistryReadHelper.ReadAdvertisementBothViews(
                registry, RegistryHiveKind.CurrentUser, owpKey, progId, AdvertisementSlotKind.OpenWithProgids));

            // Slot 2: Capabilities\FileAssociations
            if (!string.IsNullOrEmpty(capRoot))
            {
                string faKey = capRoot + @"\FileAssociations";
                var capAds = RegistryReadHelper.ReadAdvertisementBothViews(
                    registry, RegistryHiveKind.CurrentUser, faKey, ext, AdvertisementSlotKind.CapabilitiesFileAssociations);
                foreach (var ad in capAds)
                {
                    string target = ad.Snapshot.GetStringValueOrNull();
                    if (string.Equals(target, progId, StringComparison.OrdinalIgnoreCase))
                    {
                        ads.Add(ad);
                    }
                }
            }

            ClassifyGroup(progId, out string groupId, out string groupDisplay, out bool preselected, out string retriggerNote);

            return new AssociationRoute
            {
                RouteId = ProductId + "|" + ext.ToLowerInvariant() + "|" + progId,
                ProductId = ProductId,
                ProductDisplayName = DisplayName,
                GroupId = groupId,
                GroupDisplayName = groupDisplay,
                PreselectedByDefault = preselected,
                Extension = ext.ToLowerInvariant(),
                ProgId = progId,
                CapabilitiesRoot = capRoot,
                CommandLine = cmdLine,
                ResolvedExecutable = resolvedExe,
                OwnershipVerified = verified,
                OwnershipReason = reason,
                RetriggerNote = retriggerNote,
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

            string installDir = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\Doubao", "InstallDir")?.GetStringValueOrNull();
            string version = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\Doubao", "Version")?.GetStringValueOrNull();
            string dataDir = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\Doubao", "DataDir")?.GetStringValueOrNull();

            if (!string.IsNullOrWhiteSpace(version))
            {
                info.ActiveVersion = version.Trim();
            }

            if (string.IsNullOrWhiteSpace(dataDir) && !string.IsNullOrEmpty(env.LocalAppDataPath))
            {
                string defaultData = Path.Combine(env.LocalAppDataPath, "Doubao", "User Data");
                if (fs.DirectoryExists(defaultData))
                {
                    dataDir = defaultData;
                }
            }
            info.UserDataDir = dataDir;

            var candidateExes = new List<string>();
            if (!string.IsNullOrWhiteSpace(installDir))
            {
                string root = OwnershipValidator.NormalizePath(installDir);
                if (!string.IsNullOrEmpty(root))
                {
                    string iniSubDir = "app";
                    string iniPath = Path.Combine(root, "Doubao.ini");
                    if (fs.FileExists(iniPath))
                    {
                        try
                        {
                            string iniContent = fs.ReadAllText(iniPath).Trim();
                            if (!string.IsNullOrEmpty(iniContent) && iniContent.IndexOfAny(Path.GetInvalidPathChars()) < 0)
                            {
                                iniSubDir = iniContent;
                            }
                        }
                        catch { }
                    }
                    candidateExes.Add(Path.Combine(root, iniSubDir, "Doubao.exe"));
                    candidateExes.Add(Path.Combine(root, "Doubao.exe"));
                }
            }

            // Fallback: App Paths\Doubao.exe
            string appPathExe = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe", string.Empty)?.GetStringValueOrNull();
            if (!string.IsNullOrWhiteSpace(appPathExe))
            {
                candidateExes.Add(appPathExe);
            }

            // Fallback: Doubao.Word_ command
            string wordCmd = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\Classes\Doubao.Word_\shell\open\command", string.Empty)?.GetStringValueOrNull();
            string wordExe = OwnershipValidator.ExtractExecutableFromCommand(wordCmd);
            if (!string.IsNullOrWhiteSpace(wordExe))
            {
                candidateExes.Add(wordExe);
            }

            foreach (string rawExe in candidateExes)
            {
                string normExe = OwnershipValidator.NormalizePath(rawExe);
                if (string.IsNullOrEmpty(normExe) || !fs.FileExists(normExe)) continue;

                string exeDir = Path.GetDirectoryName(normExe);
                string root = !string.IsNullOrWhiteSpace(installDir)
                    ? OwnershipValidator.NormalizePath(installDir)
                    : exeDir;

                // If exe is inside <root>\app\Doubao.exe and root wasn't set, step up if Doubao.ini exists
                if (string.IsNullOrWhiteSpace(installDir) && exeDir != null)
                {
                    string parent = Path.GetDirectoryName(exeDir);
                    if (parent != null && fs.FileExists(Path.Combine(parent, "Doubao.ini")))
                    {
                        root = parent;
                    }
                }

                info.InstallRoot = root;
                info.ExecutablePath = normExe;
                info.IconSourcePath = normExe;
                info.IsInstalled = true;
                info.DetectionNotes.Add("主程序路径: " + normExe);

                // Also note icon.ico if present
                string iconIco = Path.Combine(exeDir ?? string.Empty, "icon.ico");
                if (fs.FileExists(iconIco))
                {
                    info.DetectionNotes.Add("应用图标文件可用: " + iconIco);
                }
                break;
            }

            return info;
        }

        private static List<string> DiscoverBrowserSuffixes(IRegistryStore registry)
        {
            var suffixes = new List<string>();
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            foreach (string regAppName in RegistryReadHelper.GetMergedValueNames(
                registry, RegistryHiveKind.CurrentUser, @"Software\RegisteredApplications"))
            {
                Match m = BrowserRegisteredAppRegex.Match(regAppName);
                if (!m.Success) continue;
                string val = RegistryReadHelper.ReadFirstExistingValue(
                    registry, RegistryHiveKind.CurrentUser, @"Software\RegisteredApplications", regAppName)?.GetStringValueOrNull();
                if (val != null && val.IndexOf("StartMenuInternet", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    string suffix = m.Groups[1].Value;
                    if (seen.Add(suffix)) suffixes.Add(suffix);
                }
            }

            foreach (string clientSub in RegistryReadHelper.GetMergedSubKeyNames(
                registry, RegistryHiveKind.CurrentUser, @"Software\Clients\StartMenuInternet"))
            {
                Match m = BrowserRegisteredAppRegex.Match(clientSub);
                if (m.Success)
                {
                    string suffix = m.Groups[1].Value;
                    if (seen.Add(suffix)) suffixes.Add(suffix);
                }
            }

            return suffixes;
        }

        private static string InferCapabilitiesRoot(string progId, List<string> browserSuffixes)
        {
            Match bm = BrowserProgIdRegex.Match(progId);
            if (bm.Success)
            {
                return @"Software\Clients\StartMenuInternet\Doubao." + bm.Groups[2].Value + @"\Capabilities";
            }
            return @"Software\Doubao\AppProtocolHandlers\" + progId + @"\Capabilities";
        }

        private static void ClassifyGroup(
            string progId,
            out string groupId,
            out string groupDisplay,
            out bool preselected,
            out string retriggerNote)
        {
            if (string.Equals(progId, "Doubao.Image", StringComparison.OrdinalIgnoreCase))
            {
                groupId = GroupImageId;
                groupDisplay = "豆包图片查看器 (Doubao.Image)";
                preselected = true;
                retriggerNote = "注意：下次启动豆包若云控 saman_image_viewer_config.enabled=true，可能自动重注册。";
                return;
            }

            if (BrowserProgIdRegex.IsMatch(progId))
            {
                groupId = GroupBrowserId;
                groupDisplay = "豆包浏览器文件关联 (DoubaoHTM/PDF，保留 URL 协议)";
                preselected = false; // Spec 2.2: Group 3 NOT preselected by default!
                retriggerNote = "仅清理浏览器文件关联值，保留 DoubaoHTM.* 类键及 13 个 URLAssociations 协议；版本升级后可能需重清。";
                return;
            }

            groupId = GroupDocsId;
            groupDisplay = "豆包文档与代码 (" + progId + ")";
            preselected = true;
            retriggerNote = "安装或版本升级后可能由 RegisterOfficeFileAssociationsAfterInstallOrUpdate 重写，届时重扫清理即可。";
        }

        private static int GetGroupOrder(string progId)
        {
            if (DocProgIdRegex.IsMatch(progId)) return 1;
            if (string.Equals(progId, "Doubao.Image", StringComparison.OrdinalIgnoreCase)) return 2;
            return 3;
        }

        private void InspectReadOnlyDiagnostics(
            IRegistryStore registry,
            IFileSystem fs,
            IEnvironmentContext env,
            ProductInstallInfo install,
            List<string> browserSuffixes,
            List<DiagnosticFinding> findings)
        {
            // 1) Remote_State cloud flags (read-only)
            if (!string.IsNullOrEmpty(install.UserDataDir))
            {
                string remoteStatePath = Path.Combine(install.UserDataDir, "Default", "Remote_State");
                if (fs.FileExists(remoteStatePath))
                {
                    try
                    {
                        string content = fs.ReadAllText(remoteStatePath);
                        bool? imgEnabled = ExtractNestedBoolHint(content, "saman_image_viewer_config", "enabled");
                        bool? ctxEnabled = ExtractNestedBoolHint(content, "saman_file_dragger_config", "enable_file_context_menu");
                        findings.Add(new DiagnosticFinding
                        {
                            Category = "RemoteState",
                            ProductId = ProductId,
                            Severity = (ctxEnabled == true) ? "Warning" : "Info",
                            Title = "豆包云控开关状态（Remote_State，只读）",
                            Location = remoteStatePath,
                            Detail = "图片查看器 saman_image_viewer_config.enabled=" + FormatBoolHint(imgEnabled) +
                                     "；右键菜单 saman_file_dragger_config.enable_file_context_menu=" + FormatBoolHint(ctxEnabled)
                        });
                    }
                    catch (Exception ex)
                    {
                        findings.Add(new DiagnosticFinding
                        {
                            Category = "RemoteState",
                            ProductId = ProductId,
                            Severity = "Info",
                            Title = "豆包 Remote_State 读取提示",
                            Location = remoteStatePath,
                            Detail = "无法解析 Remote_State: " + ex.Message
                        });
                    }
                }

                // 2) Update status (read-only, never modify)
                string updateInfoPath = Path.Combine(install.UserDataDir, "saman_update_info");
                string envDisallow = env.GetEnvironmentVariable("VULCAN_UPDATE_DISALLOW_AUTO_UPDATE");
                string updateDetail = "VULCAN_UPDATE_DISALLOW_AUTO_UPDATE=" +
                                      (string.IsNullOrEmpty(envDisallow) ? "<未设置>" : envDisallow);
                if (fs.FileExists(updateInfoPath))
                {
                    try
                    {
                        var uObj = StrictJson.ParseObject(fs.ReadAllText(updateInfoPath));
                        bool running = StrictJson.GetBool(uObj, "vulcan_update_is_running", false);
                        updateDetail += "；vulcan_update_is_running=" + running;
                    }
                    catch { }
                }
                findings.Add(new DiagnosticFinding
                {
                    Category = "UpdateStatus",
                    ProductId = ProductId,
                    Severity = "Info",
                    Title = "豆包自动更新状态（默认保留，不干预）",
                    Location = updateInfoPath,
                    Detail = updateDetail + "（清理流程不修改任何更新配置或环境变量）。"
                });
            }

            // 3) shellext.dll / shellextcore.dll dormant vs active status
            if (!string.IsNullOrEmpty(install.ExecutablePath))
            {
                string appDir = Path.GetDirectoryName(install.ExecutablePath);
                if (!string.IsNullOrEmpty(appDir))
                {
                    string shellExt = Path.Combine(appDir, "shellext.dll");
                    string shellExtCore = Path.Combine(appDir, "shellextcore.dll");
                    if (fs.FileExists(shellExt) || fs.FileExists(shellExtCore))
                    {
                        bool activeInReg = RegistryReadHelper.GetMergedSubKeyNames(
                            registry, RegistryHiveKind.CurrentUser, @"Software\Classes\*\shellex\ContextMenuHandlers")
                            .Any(k => k.IndexOf("Doubao", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                      k.IndexOf("豆包", StringComparison.OrdinalIgnoreCase) >= 0);

                        findings.Add(new DiagnosticFinding
                        {
                            Category = "ShellExt",
                            ProductId = ProductId,
                            Severity = activeInReg ? "Warning" : "Info",
                            Title = activeInReg
                                ? "豆包 shellext.dll 右键菜单扩展已激活（只读报告）"
                                : "豆包 shellext.dll 存在且当前休眠（只读报告）",
                            Location = shellExt,
                            Detail = activeInReg
                                ? "检测到 *\\shellex\\ContextMenuHandlers 存在豆包右键扩展项。"
                                : "模块已随包存在，但当前 *\\shellex\\ContextMenuHandlers 未见激活项（受云控开关控制）。"
                        });
                    }
                }
            }

            // 4) HKLM read-only check
            foreach (string regApp in RegistryReadHelper.GetMergedValueNames(
                registry, RegistryHiveKind.LocalMachine, @"Software\RegisteredApplications"))
            {
                if (regApp.StartsWith("Doubao", StringComparison.OrdinalIgnoreCase))
                {
                    findings.Add(new DiagnosticFinding
                    {
                        Category = "HKLM",
                        ProductId = ProductId,
                        Severity = "Warning",
                        Title = "检测到 HKLM 豆包注册项（首版仅只读报告）",
                        Location = @"HKLM\Software\RegisteredApplications\" + regApp,
                        Detail = "首版不对 HKLM 执行写入。"
                    });
                }
            }

            // 5) Protected anchors
            foreach (string suffix in browserSuffixes)
            {
                string urlAssocKey = @"Software\Clients\StartMenuInternet\Doubao." + suffix + @"\Capabilities\URLAssociations";
                var urls = RegistryReadHelper.GetMergedValueNames(registry, RegistryHiveKind.CurrentUser, urlAssocKey);
                if (urls.Count > 0)
                {
                    findings.Add(new DiagnosticFinding
                    {
                        Category = "ProtectedAnchor",
                        ProductId = ProductId,
                        Severity = "Protected",
                        Title = "已保护豆包浏览器 URL 协议（" + urls.Count + " 项）与 DoubaoHTM." + suffix + " 类键",
                        Location = @"HKCU\" + urlAssocKey,
                        Detail = "协议: " + string.Join(", ", urls.OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
                    });
                }
            }

            if (RegistryReadHelper.KeyExistsAnyView(registry, RegistryHiveKind.CurrentUser, @"Software\Classes\doubao") ||
                RegistryReadHelper.KeyExistsAnyView(registry, RegistryHiveKind.CurrentUser, @"Software\Classes\doubaoapp"))
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "ProtectedAnchor",
                    ProductId = ProductId,
                    Severity = "Protected",
                    Title = "已保护豆包私有协议（doubao:// / DoubaoLinkRouter / doubaoapp://）",
                    Location = @"HKCU\Software\Classes\{doubao, doubaoapp}",
                    Detail = "受硬编码 Denylist 保护，绝不触碰。"
                });
            }

            var noOpenWith = RegistryReadHelper.ReadFirstExistingValue(
                registry, RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\Doubao.exe", "NoOpenWith");
            if (noOpenWith != null && noOpenWith.ValueExists)
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "ProtectedAnchor",
                    ProductId = ProductId,
                    Severity = "Protected",
                    Title = "已保护 Applications\\Doubao.exe\\NoOpenWith",
                    Location = @"HKCU\Software\Classes\Applications\Doubao.exe\NoOpenWith",
                    Detail = "保留 NoOpenWith=\"\"，防止裸 Doubao.exe 暴露于打开方式列表。"
                });
            }

            if (RegistryReadHelper.KeyExistsAnyView(registry, RegistryHiveKind.CurrentUser, @"Software\DoubaoImeIdentity"))
            {
                findings.Add(new DiagnosticFinding
                {
                    Category = "ProtectedAnchor",
                    ProductId = ProductId,
                    Severity = "Protected",
                    Title = "已保护未证实归属键 HKCU\\Software\\DoubaoImeIdentity",
                    Location = @"HKCU\Software\DoubaoImeIdentity",
                    Detail = "疑为豆包输入法相关键，硬编码 Denylist 严禁触碰。"
                });
            }
        }

        private static bool? ExtractNestedBoolHint(string jsonText, string sectionName, string fieldName)
        {
            if (string.IsNullOrEmpty(jsonText)) return null;
            // Remote_State can contain nested JSON strings or objects; try structured parse first, then bounded regex fallback
            try
            {
                var root = StrictJson.ParseObject(jsonText);
                if (TryFindBoolInObject(root, sectionName, fieldName, out bool found))
                {
                    return found;
                }
            }
            catch
            {
                // Fallback to bounded regex on raw text if Remote_State has non-standard JSON
            }

            int secIdx = jsonText.IndexOf(sectionName, StringComparison.OrdinalIgnoreCase);
            if (secIdx < 0) return null;
            int windowLen = Math.Min(2000, jsonText.Length - secIdx);
            string slice = jsonText.Substring(secIdx, windowLen);
            Match m = Regex.Match(slice, @"""?" + Regex.Escape(fieldName) + @"""?\s*\\?:\s*(true|false)", RegexOptions.IgnoreCase);
            if (m.Success)
            {
                return string.Equals(m.Groups[1].Value, "true", StringComparison.OrdinalIgnoreCase);
            }
            return null;
        }

        private static bool TryFindBoolInObject(object node, string sectionName, string fieldName, out bool result)
        {
            result = false;
            var dict = node as Dictionary<string, object>;
            if (dict == null) return false;

            if (dict.TryGetValue(sectionName, out object sectionVal))
            {
                if (sectionVal is Dictionary<string, object> secDict &&
                    secDict.TryGetValue(fieldName, out object fVal) && fVal is bool b)
                {
                    result = b;
                    return true;
                }
                if (sectionVal is string nestedJson)
                {
                    try
                    {
                        var parsed = StrictJson.ParseObject(nestedJson);
                        if (parsed.TryGetValue(fieldName, out object fVal2) && fVal2 is bool b2)
                        {
                            result = b2;
                            return true;
                        }
                    }
                    catch { }
                }
            }

            foreach (object child in dict.Values)
            {
                if (child is Dictionary<string, object> && TryFindBoolInObject(child, sectionName, fieldName, out result))
                {
                    return true;
                }
            }
            return false;
        }

        private static string FormatBoolHint(bool? b)
        {
            if (!b.HasValue) return "<未检出>";
            return b.Value ? "true" : "false";
        }

        private static bool VerifyOwnership(ProductInstallInfo install, string resolvedExe, out string reason)
        {
            if (install == null || !install.IsInstalled || string.IsNullOrEmpty(install.InstallRoot))
            {
                reason = "未检测到磁盘上有效的豆包安装目录，归属未验证（仅只读报告）。";
                return false;
            }
            if (string.IsNullOrEmpty(resolvedExe))
            {
                reason = "未找到对应的 shell\\open\\command 可执行路径，归属未验证。";
                return false;
            }
            if (!OwnershipValidator.IsExecutableUnderInstallRoot(resolvedExe, install.InstallRoot, "Doubao.exe"))
            {
                reason = "命令目标 '" + resolvedExe + "' 不在已验证安装目录 '" + install.InstallRoot + "' 下，拒绝清理。";
                return false;
            }
            reason = "已验证指向安装目录内主程序: " + resolvedExe;
            return true;
        }

        private static bool IsExtensionName(string name)
        {
            return !string.IsNullOrEmpty(name) && name.Length >= 2 && name[0] == '.' && name.IndexOf('\\') < 0;
        }

        private static void AddEdge(Dictionary<string, DoubaoEdgeAccumulator> map, string ext, string progId, string capRoot)
        {
            string normExt = ext.ToLowerInvariant();
            string key = normExt + "|" + progId;
            if (!map.TryGetValue(key, out DoubaoEdgeAccumulator existing))
            {
                map[key] = new DoubaoEdgeAccumulator
                {
                    Extension = normExt,
                    ProgId = progId,
                    CapabilitiesRoot = capRoot
                };
            }
            else if (string.IsNullOrEmpty(existing.CapabilitiesRoot) && !string.IsNullOrEmpty(capRoot))
            {
                existing.CapabilitiesRoot = capRoot;
            }
        }

        private sealed class DoubaoEdgeAccumulator
        {
            public string Extension { get; set; }
            public string ProgId { get; set; }
            public string CapabilitiesRoot { get; set; }
        }
    }
}
