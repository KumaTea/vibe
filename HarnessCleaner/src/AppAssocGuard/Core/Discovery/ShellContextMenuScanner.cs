using System;
using System.Collections.Generic;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Discovery
{
    /// <summary>
    /// Read-only scanner for the 9 standard Windows Explorer context menu registry locations.
    /// Detects both active COM handlers (e.g. Doubao shellext.dll) and verb shells. Never writes.
    /// </summary>
    public static class ShellContextMenuScanner
    {
        public static readonly string[] StandardContextMenuLocations = new[]
        {
            @"Software\Classes\*\shell",
            @"Software\Classes\*\shellex\ContextMenuHandlers",
            @"Software\Classes\Directory\shell",
            @"Software\Classes\Directory\Background\shell",
            @"Software\Classes\Directory\shellex\ContextMenuHandlers",
            @"Software\Classes\Folder\shell",
            @"Software\Classes\Drive\shell",
            @"Software\Classes\DesktopBackground\Shell",
            @"Software\Classes\AllFilesystemObjects\shell"
        };

        private static readonly string[] TargetTokens = new[]
        {
            "WorkBuddy",
            "Doubao",
            "豆包",
            "shellext.dll",
            "shellextcore.dll"
        };

        public static List<DiagnosticFinding> Scan(IRegistryStore registry)
        {
            var findings = new List<DiagnosticFinding>();
            ScanHive(registry, RegistryHiveKind.CurrentUser, findings);
            ScanHive(registry, RegistryHiveKind.LocalMachine, findings);
            return findings;
        }

        private static void ScanHive(IRegistryStore registry, RegistryHiveKind hive, List<DiagnosticFinding> findings)
        {
            string hivePrefix = RegistryValueSnapshot.FormatHivePrefix(hive);

            foreach (string loc in StandardContextMenuLocations)
            {
                var children = RegistryReadHelper.GetMergedSubKeyNames(registry, hive, loc);
                foreach (string child in children)
                {
                    string childPath = loc + @"\" + child;
                    string defVal = RegistryReadHelper.ReadFirstExistingValue(registry, hive, childPath, string.Empty)?.GetStringValueOrNull();
                    string cmdVal = RegistryReadHelper.ReadFirstExistingValue(registry, hive, childPath + @"\command", string.Empty)?.GetStringValueOrNull();

                    // If this is a ContextMenuHandlers CLSID reference, resolve InprocServer32 read-only
                    string clsidServer = null;
                    if (!string.IsNullOrEmpty(defVal) && defVal.StartsWith("{", StringComparison.Ordinal) && defVal.EndsWith("}", StringComparison.Ordinal))
                    {
                        clsidServer = RegistryReadHelper.ReadFirstExistingValue(
                            registry, hive, @"Software\Classes\CLSID\" + defVal + @"\InprocServer32", string.Empty)?.GetStringValueOrNull();
                        if (string.IsNullOrEmpty(clsidServer) && hive == RegistryHiveKind.CurrentUser)
                        {
                            clsidServer = RegistryReadHelper.ReadFirstExistingValue(
                                registry, RegistryHiveKind.LocalMachine, @"Software\Classes\CLSID\" + defVal + @"\InprocServer32", string.Empty)?.GetStringValueOrNull();
                        }
                    }

                    string matchedProduct = MatchProduct(child, defVal, cmdVal, clsidServer);
                    if (matchedProduct != null)
                    {
                        findings.Add(new DiagnosticFinding
                        {
                            Category = "ContextMenu",
                            ProductId = matchedProduct,
                            Severity = "Warning",
                            Title = "检测到 Explorer 右键菜单项（只读报告）",
                            Location = hivePrefix + @"\" + childPath,
                            Detail = "Default=" + (defVal ?? "<空>") +
                                     (string.IsNullOrEmpty(cmdVal) ? "" : "；Command=" + cmdVal) +
                                     (string.IsNullOrEmpty(clsidServer) ? "" : "；InprocServer32=" + clsidServer)
                        });
                    }
                }
            }
        }

        private static string MatchProduct(params string[] values)
        {
            foreach (string v in values)
            {
                if (string.IsNullOrEmpty(v)) continue;
                if (v.IndexOf("WorkBuddy", StringComparison.OrdinalIgnoreCase) >= 0) return ProductIds.WorkBuddy;
                if (v.IndexOf("Doubao", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    v.IndexOf("豆包", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    v.IndexOf("shellextcore.dll", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    return ProductIds.Doubao;
                }
            }
            return null;
        }
    }
}
