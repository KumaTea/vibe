using System;
using System.Collections.Generic;
using System.Linq;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Tests.Fakes;

namespace AppAssocGuard.Tests.Fixtures
{
    /// <summary>
    /// Exact R1/R2 forensic golden fixture (WorkBuddy 5.13.2: 10 ProgIDs / 37 exts;
    /// Doubao 2.40.20: 9 ProgIDs / 31 distinct exts / 34 routes; 53 unique exts / 71 routes / 179 physical values).
    /// </summary>
    public sealed class GoldenR1R2Fixture
    {
        private static readonly DateTime UnixEpoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);
        public const long WorkBuddyMtimeMs = 1796234242000L;

        public FakeRegistryStore Registry { get; } = new FakeRegistryStore();
        public FakeFileSystem FileSystem { get; } = new FakeFileSystem();
        public FakeProcessChecker ProcessChecker { get; } = new FakeProcessChecker();
        public FakeAssociationQuery AssocQuery { get; } = new FakeAssociationQuery();
        public FakeShellNotifier ShellNotifier { get; } = new FakeShellNotifier();
        public FakeEnvironmentContext Env { get; } = new FakeEnvironmentContext();
        public FakeOperationLock OpLock { get; } = new FakeOperationLock();
        public string BrowserSuffix { get; }

        public GoldenR1R2Fixture(string browserSuffix = "EXAMPLE234567234567234567A")
        {
            BrowserSuffix = browserSuffix;
            SeedWorkBuddy();
            SeedDoubao(browserSuffix);
            Registry.ResetCounters();
            FileSystem.ResetCounters();
        }

        private void SeedWorkBuddy()
        {
            string wbRoot = @"D:\Apps\WorkBuddy";
            string wbExe = wbRoot + @"\WorkBuddy.exe";
            string wbIconRoot = wbRoot + @"\versions\5.13.2";
            DateTime mtimeUtc = UnixEpoch.AddMilliseconds(WorkBuddyMtimeMs);

            FileSystem.SeedFile(wbExe, "MZ", mtimeUtc);
            FileSystem.SeedFile(wbRoot + @"\activation.record", "WB-ACTIVATION-1\n5\nhealthy\n5.13.2\n-\n0\n");
            FileSystem.SeedFile(wbIconRoot + @"\resources\app.asar", "asar");
            FileSystem.SeedFile(wbRoot + @"\WorkBuddyShareTarget.msix", "msix");

            var wbFamilies = new Dictionary<string, string[]>
            {
                { "WorkBuddy.doc", new[] { ".doc", ".docm", ".docx", ".dot", ".dotm", ".dotx", ".wps", ".wpt" } },
                { "WorkBuddy.xls", new[] { ".csv", ".xls", ".xlsm", ".xlsx", ".xlt", ".xltm", ".xltx" } },
                { "WorkBuddy.ppt", new[] { ".pot", ".potm", ".potx", ".ppt", ".pptm", ".pptx" } },
                { "WorkBuddy.pdf", new[] { ".pdf" } },
                { "WorkBuddy.md", new[] { ".md" } },
                { "WorkBuddy.html", new[] { ".html", ".mht", ".mhtml" } },
                { "WorkBuddy.txt", new[] { ".txt" } },
                { "WorkBuddy.image", new[] { ".jpeg", ".jpg", ".png", ".svg", ".webp" } },
                { "WorkBuddy.audio", new[] { ".aac", ".m4a", ".mp3", ".wav" } },
                { "WorkBuddy.xmind", new[] { ".xmind" } }
            };

            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\RegisteredApplications", "WorkBuddy", @"Software\Classes\WorkBuddy.Capabilities");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\WorkBuddy.Capabilities", "ApplicationName", "WorkBuddy");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\WorkBuddy.exe", "NoOpenWith", string.Empty);
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\WorkBuddy.exe\shell\open\command", string.Empty, "\"" + wbExe + "\" \"%1\"");

            // Protected anchors
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\workbuddy", string.Empty, "URL:workbuddy");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\workbuddy", "URL Protocol", string.Empty);
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\workbuddy\shell\open\command", string.Empty, "\"" + wbExe + "\" \"%1\"");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\buddy-app\shell\open\command", string.Empty, "\"" + wbExe + "\" \"%1\"");
            Registry.SeedKey(RegistryHiveKind.LocalMachine, @"SYSTEM\CurrentControlSet\Services\WbXdeskSvc");
            Registry.SeedKey(RegistryHiveKind.CurrentUser, @"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages\WorkBuddyShareTarget_5.13.2.0_neutral__fv0hcek9q9tbw");

            var allExts = new List<string>();
            foreach (var kv in wbFamilies)
            {
                string progId = kv.Key;
                Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + progId, string.Empty, "WorkBuddy Document");
                Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + progId + @"\shell\open\command", string.Empty, "\"" + wbExe + "\" \"%1\"");

                foreach (string ext in kv.Value)
                {
                    allExts.Add(ext.TrimStart('.'));
                    Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + ext + @"\OpenWithProgids", progId, string.Empty);
                    Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\WorkBuddy.Capabilities\FileAssociations", ext, progId);
                    Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\WorkBuddy.exe\SupportedTypes", ext, string.Empty);
                }
            }

            allExts.Sort(StringComparer.Ordinal);
            string marker = string.Format(
                "v10:win32:5.13.2:{0}:{1}:WorkBuddy:user:{2}:{3}",
                wbExe, wbIconRoot, WorkBuddyMtimeMs, string.Join(",", allExts));

            FileSystem.SeedFile(
                Env.UserProfilePath + @"\.workbuddy\settings.json",
                "{\n  \"officeFileAssociationsRepairMarker\": \"" + marker.Replace("\\", "\\\\") + "\",\n  \"officeMarkdownDefaultClaimAttempted\": true\n}");
            FileSystem.SeedFile(
                Env.UserProfilePath + @"\.workbuddy\app\app-config.json",
                "{ \"startupForceAutoUpdate\": true }");
        }

        private void SeedDoubao(string suffix)
        {
            string dbRoot = @"D:\Apps\Doubao";
            string dbExe = dbRoot + @"\app\Doubao.exe";
            string dbData = Env.LocalAppDataPath + @"\Doubao\User Data";

            FileSystem.SeedFile(dbRoot + @"\Doubao.ini", "app\n");
            FileSystem.SeedFile(dbExe, "MZ");
            FileSystem.SeedFile(dbRoot + @"\app\shellext.dll", "MZ");
            FileSystem.SeedFile(dbRoot + @"\app\shellextcore.dll", "MZ");
            FileSystem.SeedFile(dbData + @"\Default\Remote_State",
                "{ \"saman_image_viewer_config\": { \"enabled\": true }, \"saman_file_dragger_config\": { \"enable_file_context_menu\": false } }");
            FileSystem.SeedFile(dbData + @"\saman_update_info",
                "{ \"vulcan_update_is_running\": false, \"vulcan_update_block_versions\": [] }");

            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Doubao", "InstallDir", dbRoot + @"\");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Doubao", "Version", "2.40.20");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Doubao", "DataDir", dbData);

            // Protected anchors
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\Doubao.exe", "NoOpenWith", string.Empty);
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe", string.Empty, dbExe);
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\doubao", string.Empty, "URL:doubao");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\doubao", "URL Protocol", string.Empty);
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\doubaoapp", string.Empty, "URL:doubaoapp");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\CLSID\{B8A67BE8-83D6-4C54-8891-BF0FD45B905D}\LocalServer32", string.Empty, "\"" + dbExe + "\" ----AppNotificationActivated:");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\AppUserModelId\{7B0250C3-6212-4D0D-9B0F-834F51FE7105}", "DisplayName", "豆包");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\DoubaoImeIdentity", "Id", "keep-me");

            // Group 1 (6 doc ProgIDs) + Group 2 (Doubao.Image 16 exts)
            var appHandlers = new Dictionary<string, string[]>
            {
                { "Doubao.Word_", new[] { ".doc", ".docx" } },
                { "Doubao.Excel_", new[] { ".xls", ".xlsx" } },
                { "Doubao.CSV_", new[] { ".csv" } },
                { "Doubao.PPT_", new[] { ".pptx" } },
                { "Doubao.Markdown_", new[] { ".md" } },
                { "Doubao.Html_", new[] { ".htm", ".html" } },
                { "Doubao.Image", new[] { ".apng", ".avif", ".avifs", ".bmp", ".cur", ".dib", ".gif", ".ico", ".jfif", ".jpe", ".jpeg", ".jpg", ".png", ".rle", ".web", ".webp" } }
            };

            foreach (var kv in appHandlers)
            {
                string progId = kv.Key;
                string capRoot = @"Software\Doubao\AppProtocolHandlers\" + progId + @"\Capabilities";
                Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\RegisteredApplications", progId, capRoot);
                Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + progId + @"\shell\open\command", string.Empty, "\"" + dbExe + "\" --single-argument %1");

                foreach (string ext in kv.Value)
                {
                    Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + ext + @"\OpenWithProgids", progId, string.Empty);
                    Registry.SeedStringValue(RegistryHiveKind.CurrentUser, capRoot + @"\FileAssociations", ext, progId);
                }
            }

            // Group 3: Browser file associations (9 exts) + 13 protected URL associations
            string browserAppName = "Doubao." + suffix;
            string browserCapRoot = @"Software\Clients\StartMenuInternet\" + browserAppName + @"\Capabilities";
            string htmProgId = "DoubaoHTM." + suffix;
            string pdfProgId = "DoubaoPDF." + suffix;

            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\RegisteredApplications", browserAppName, browserCapRoot);
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + htmProgId + @"\shell\open\command", string.Empty, "\"" + dbExe + "\" --single-argument %1");
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + pdfProgId + @"\shell\open\command", string.Empty, "\"" + dbExe + "\" --single-argument %1");

            string[] htmExts = new[] { ".htm", ".html", ".mhtml", ".shtml", ".svg", ".webp", ".xht", ".xhtml" };
            foreach (string ext in htmExts)
            {
                Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\" + ext + @"\OpenWithProgids", htmProgId, string.Empty);
                Registry.SeedStringValue(RegistryHiveKind.CurrentUser, browserCapRoot + @"\FileAssociations", ext, htmProgId);
            }

            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\.pdf\OpenWithProgids", pdfProgId, string.Empty);
            Registry.SeedStringValue(RegistryHiveKind.CurrentUser, browserCapRoot + @"\FileAssociations", ".pdf", pdfProgId);

            string[] urlSchemes = new[] { "http", "https", "irc", "mailto", "mms", "news", "nntp", "sms", "smsto", "snews", "tel", "urn", "webcal" };
            foreach (string scheme in urlSchemes)
            {
                Registry.SeedStringValue(RegistryHiveKind.CurrentUser, browserCapRoot + @"\URLAssociations", scheme, htmProgId);
            }
        }
    }
}
