using System;
using System.Linq;
using AppAssocGuard.Core.Discovery;
using AppAssocGuard.Core.Execution;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Planning;
using AppAssocGuard.Core.Rules;
using AppAssocGuard.Tests.Fixtures;
using Xunit;

namespace AppAssocGuard.Tests
{
    public sealed class SafetyAndDenylistTests
    {
        [Theory]
        [InlineData(RegistryHiveKind.LocalMachine, @"Software\Classes\.pdf\OpenWithProgids", "WorkBuddy.pdf")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.md\UserChoice", "ProgId")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.md\UserChoiceLatest\ProgId", "ProgId")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice", "ProgId")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations", "https")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\WorkBuddy.exe", "NoOpenWith")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\Applications\Doubao.exe", "NoOpenWith")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\workbuddy", "URL Protocol")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\buddy-app\shell\open\command", "")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\doubao\shell\open\command", "")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\doubaoapp", "URL Protocol")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\DoubaoHTM.EXAMPLE234567234567234567A", "AppUserModelId")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe", "Path")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\CLSID\{B8A67BE8-83D6-4C54-8891-BF0FD45B905D}\LocalServer32", "")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\AppUserModelId\{7B0250C3-6212-4D0D-9B0F-834F51FE7105}", "DisplayName")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkBuddy", "DisplayName")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\DoubaoImeIdentity", "Id")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts", "WorkBuddy.pdf_.pdf")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.md\OpenWithList", "MRUList")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\RegisteredApplications", "WorkBuddy")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\.md", "")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\.md", "Markdown_backup")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Environment", "WORKBUDDY_UPDATE_URL")]
        [InlineData(RegistryHiveKind.CurrentUser, @"Software\Classes\.pdf\OpenWithProgids", "AcroExch.Document.DC")]
        public void ProtectedPathDenylist_HardBlocksAllProtectedTargets(RegistryHiveKind hive, string subKey, string valueName)
        {
            var res = ProtectedPathDenylist.ValidateValueMutation(hive, subKey, valueName);
            Assert.False(res.IsAllowed);
            Assert.False(string.IsNullOrWhiteSpace(res.DenialReason));
        }

        [Theory]
        [InlineData(@"Software\Classes\.pdf\OpenWithProgids", "WorkBuddy.pdf")]
        [InlineData(@"Software\Classes\WorkBuddy.Capabilities\FileAssociations", ".pdf")]
        [InlineData(@"Software\Classes\Applications\WorkBuddy.exe\SupportedTypes", ".pdf")]
        [InlineData(@"Software\Classes\.docx\OpenWithProgids", "Doubao.Word_")]
        [InlineData(@"Software\Doubao\AppProtocolHandlers\Doubao.Word_\Capabilities\FileAssociations", ".docx")]
        [InlineData(@"Software\Doubao\AppProtocolHandlers\Doubao.Image\Capabilities\FileAssociations", ".avifs")]
        [InlineData(@"Software\Clients\StartMenuInternet\Doubao.ABCDEFGH23456789ZYXWVUTSRQ\Capabilities\FileAssociations", ".html")]
        public void ProtectedPathDenylist_AllowsVerifiedAdvertisementSlots(string subKey, string valueName)
        {
            var res = ProtectedPathDenylist.ValidateValueMutation(RegistryHiveKind.CurrentUser, subKey, valueName);
            Assert.True(res.IsAllowed, res.DenialReason);
        }

        [Fact]
        public void EffectiveDefaultCheck_BlocksExplicitDefaults_AllowsImplicitSoleCandidateFallback()
        {
            var fx = new GoldenR1R2Fixture();

            // 1) Implicit sole-candidate fallback (e.g. .wps when WPS Office is not installed:
            //    AssocQueryStringW returns WorkBuddy.doc, but UserChoice / UserChoiceLatest / direct Default are all absent)
            fx.AssocQuery.Defaults[".wps"] = new EffectiveAssociationInfo
            {
                Extension = ".wps",
                EffectiveProgId = "WorkBuddy.doc",
                EffectiveExecutable = @"D:\Apps\WorkBuddy\WorkBuddy.exe",
                FriendlyAppName = "WorkBuddy",
                QuerySucceeded = true
            };

            // 2) Explicit default via HKCU direct extension (Default)
            fx.Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\.md", string.Empty, "WorkBuddy.md");
            fx.AssocQuery.Defaults[".md"] = new EffectiveAssociationInfo
            {
                Extension = ".md",
                EffectiveProgId = "WorkBuddy.md",
                EffectiveExecutable = @"D:\Apps\WorkBuddy\WorkBuddy.exe",
                FriendlyAppName = "WorkBuddy",
                QuerySucceeded = true
            };

            // 3) Explicit default via UserChoiceLatest
            fx.Registry.SeedStringValue(
                RegistryHiveKind.CurrentUser,
                @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.png\UserChoiceLatest\ProgId",
                "ProgId",
                "Doubao.Image");

            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();

            var wbWps = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".wps");
            var wbMd = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".md");
            var dbPng = snap.Routes.Single(r => r.ProductId == ProductIds.Doubao && r.Extension == ".png");
            var wbPng = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".png");

            // Implicit sole fallback is NOT blocked and IS cleanable!
            Assert.Equal(DefaultOwnershipKind.ImplicitSoleFallback, wbWps.DefaultOwnership);
            Assert.False(wbWps.IsBlockedByCurrentDefault);

            // Explicit defaults ARE strictly blocked!
            Assert.Equal(DefaultOwnershipKind.ExplicitDefault, wbMd.DefaultOwnership);
            Assert.True(wbMd.IsBlockedByCurrentDefault);
            Assert.Equal(DefaultOwnershipKind.ExplicitDefault, dbPng.DefaultOwnership);
            Assert.True(dbPng.IsBlockedByCurrentDefault);
            Assert.False(wbPng.IsBlockedByCurrentDefault); // Owned by Doubao, not WorkBuddy

            var planner = new CleanupPlanner();
            CleanupPlan plan = planner.BuildPlan(snap, new[] { wbWps.RouteId, wbMd.RouteId, dbPng.RouteId });
            Assert.Equal(3, plan.Operations.Count); // Only .wps (3 WorkBuddy slots) is planned
            Assert.Equal(2, plan.SkippedRoutes.Count); // .md and .png skipped
        }

        [Fact]
        public void Executor_BlocksWhenTargetProcessIsRunning_AndPerformsZeroWrites()
        {
            var fx = new GoldenR1R2Fixture();
            fx.ProcessChecker.Running.Add(new RunningProcessInfo { ProcessName = "WorkBuddy", Pid = 4321 });

            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();
            CleanupPlan plan = new CleanupPlanner().BuildPlan(snap, CleanupPlanner.GetDefaultRecommendedRouteIds(snap, ProductIds.WorkBuddy));

            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);
            ExecutionResult res = executor.Execute(plan, @"C:\Journals", allowRunningProcessOverride: false);

            Assert.False(res.Succeeded);
            Assert.True(res.BlockedByRunningProcess);
            Assert.Equal(0, fx.Registry.WriteOperationCount);
            Assert.Equal(0, fx.ShellNotifier.NotifyCount);
        }

        [Fact]
        public void FullFileCleanup_PreservesAllProtectedAnchorsUrlClaimsAndUpdateConfigs()
        {
            var fx = new GoldenR1R2Fixture();
            string settingsBefore = fx.FileSystem.ReadAllText(fx.Env.UserProfilePath + @"\.workbuddy\settings.json");
            string appCfgBefore = fx.FileSystem.ReadAllText(fx.Env.UserProfilePath + @"\.workbuddy\app\app-config.json");
            string updateInfoBefore = fx.FileSystem.ReadAllText(fx.Env.LocalAppDataPath + @"\Doubao\User Data\saman_update_info");

            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();
            // Select ALL 71 routes (including Doubao browser file routes)
            CleanupPlan plan = new CleanupPlanner().BuildPlan(snap, snap.Routes.Select(r => r.RouteId));
            Assert.Equal(179, plan.Operations.Count);

            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);
            ExecutionResult res = executor.Execute(plan, @"C:\Journals");
            Assert.True(res.Succeeded, res.SummaryMessage);

            // All 13 browser URL claims survive!
            string urlAssocKey = @"Software\Clients\StartMenuInternet\Doubao." + fx.BrowserSuffix + @"\Capabilities\URLAssociations";
            Assert.Equal(13, fx.Registry.GetValueNames(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, urlAssocKey).Length);
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\DoubaoHTM." + fx.BrowserSuffix));

            // All private protocols, NoOpenWith, App Paths, Notification COM, DoubaoImeIdentity survive!
            Assert.True(fx.Registry.ReadValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\Applications\WorkBuddy.exe", "NoOpenWith").ValueExists);
            Assert.True(fx.Registry.ReadValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\Applications\Doubao.exe", "NoOpenWith").ValueExists);
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\workbuddy"));
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\buddy-app"));
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\doubao"));
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\doubaoapp"));
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\CLSID\{B8A67BE8-83D6-4C54-8891-BF0FD45B905D}\LocalServer32"));
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\DoubaoImeIdentity"));
            Assert.True(fx.Registry.KeyExists(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe"));

            // WorkBuddy marker & both auto-update configs completely untouched!
            Assert.Equal(settingsBefore, fx.FileSystem.ReadAllText(fx.Env.UserProfilePath + @"\.workbuddy\settings.json"));
            Assert.Equal(appCfgBefore, fx.FileSystem.ReadAllText(fx.Env.UserProfilePath + @"\.workbuddy\app\app-config.json"));
            Assert.Equal(updateInfoBefore, fx.FileSystem.ReadAllText(fx.Env.LocalAppDataPath + @"\Doubao\User Data\saman_update_info"));
        }
    }
}
