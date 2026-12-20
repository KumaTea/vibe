using System;
using System.IO;
using System.Linq;
using AppAssocGuard.Core.Discovery;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Planning;
using AppAssocGuard.Core.Rules;
using AppAssocGuard.Tests.Fixtures;
using Xunit;

namespace AppAssocGuard.Tests
{
    public sealed class GoldenFixtureDiscoveryTests
    {
        [Fact]
        public void Scan_GoldenR1R2Fixture_MatchesExactCountsWithZeroWrites()
        {
            var fx = new GoldenR1R2Fixture();
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);

            ScanSnapshot snap = builder.Scan();

            // Gate 1: Zero registry writes, zero file writes, zero SHChangeNotify during scan
            Assert.Equal(0, fx.Registry.WriteOperationCount);
            Assert.Equal(0, fx.FileSystem.WriteCount);
            Assert.Equal(0, fx.ShellNotifier.NotifyCount);

            // Gate 2: Exact R1/R2 counts
            Assert.Equal(71, snap.Routes.Count);
            Assert.Equal(53, snap.Routes.Select(r => r.Extension).Distinct(StringComparer.OrdinalIgnoreCase).Count());
            Assert.Equal(19, snap.Routes.Select(r => r.ProgId).Distinct(StringComparer.OrdinalIgnoreCase).Count());
            Assert.Equal(179, snap.Routes.Sum(r => r.Advertisements.Count)); // 71 OWP + 71 FileAssoc + 37 SupportedTypes

            var wbRoutes = snap.Routes.Where(r => r.ProductId == ProductIds.WorkBuddy).ToList();
            Assert.Equal(37, wbRoutes.Count);
            Assert.Equal(10, wbRoutes.Select(r => r.ProgId).Distinct(StringComparer.OrdinalIgnoreCase).Count());
            Assert.Equal(111, wbRoutes.Sum(r => r.Advertisements.Count));

            var dbRoutes = snap.Routes.Where(r => r.ProductId == ProductIds.Doubao).ToList();
            Assert.Equal(34, dbRoutes.Count);
            Assert.Equal(31, dbRoutes.Select(r => r.Extension).Distinct(StringComparer.OrdinalIgnoreCase).Count());
            Assert.Equal(9, dbRoutes.Select(r => r.ProgId).Distinct(StringComparer.OrdinalIgnoreCase).Count());
            Assert.Equal(68, dbRoutes.Sum(r => r.Advertisements.Count));

            // Literal .web and .avifs preserved
            Assert.Contains(dbRoutes, r => r.ProgId == "Doubao.Image" && r.Extension == ".web");
            Assert.Contains(dbRoutes, r => r.ProgId == "Doubao.Image" && r.Extension == ".avifs");

            // Dual routes in Doubao (.htm, .html, .webp) detected
            var doubaoDualExts = dbRoutes
                .Where(r => r.HasDualRouteInSameProduct)
                .Select(r => r.Extension)
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .OrderBy(x => x, StringComparer.OrdinalIgnoreCase)
                .ToArray();
            Assert.Equal(new[] { ".htm", ".html", ".webp" }, doubaoDualExts);

            // Group 3 (Browser) NOT preselected by default
            Assert.All(dbRoutes.Where(r => r.GroupId == DoubaoAdapter.GroupBrowserId), r => Assert.False(r.PreselectedByDefault));
            Assert.All(dbRoutes.Where(r => r.GroupId == DoubaoAdapter.GroupDocsId), r => Assert.True(r.PreselectedByDefault));
            Assert.All(dbRoutes.Where(r => r.GroupId == DoubaoAdapter.GroupImageId), r => Assert.True(r.PreselectedByDefault));

            // WorkBuddy 9-segment v10 marker parsed and Matched
            Assert.NotNull(snap.WorkBuddyMarker);
            Assert.Equal(MarkerMatchStatus.Matched, snap.WorkBuddyMarker.Status);
            Assert.Equal(9, snap.WorkBuddyMarker.SegmentCount);
            Assert.Equal("5.13.2", snap.WorkBuddyMarker.MarkerAppVersion);
            Assert.Equal(37, snap.WorkBuddyMarker.MarkerExtensions.Count);
        }

        [Fact]
        public void Scan_DynamicDoubaoBrowserSuffix_DiscoversNonHardcodedSuffix()
        {
            const string customSuffix = "ABCDEFGH23456789ZYXWVUTSRQ";
            var fx = new GoldenR1R2Fixture(customSuffix);
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);

            ScanSnapshot snap = builder.Scan();

            Assert.Equal(customSuffix, snap.Products[ProductIds.Doubao].DynamicBrowserSuffix);
            Assert.Equal(8, snap.Routes.Count(r => r.ProgId == "DoubaoHTM." + customSuffix));
            Assert.Equal(1, snap.Routes.Count(r => r.ProgId == "DoubaoPDF." + customSuffix));
        }

        [Fact]
        public void Planner_WhenDoubaoBrowserUnselected_EmitsResidualRouteWarningsForDualRoutes()
        {
            var fx = new GoldenR1R2Fixture();
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();

            var planner = new CleanupPlanner();
            var recommended = CleanupPlanner.GetDefaultRecommendedRouteIds(snap, ProductIds.Doubao);
            CleanupPlan plan = planner.BuildPlan(snap, recommended);

            // Recommended Doubao = 9 docs + 16 image = 25 routes * 2 slots = 50 ops (9 browser routes excluded)
            Assert.Equal(50, plan.Operations.Count);
            Assert.NotEmpty(plan.PlanId);

            // Residual route warnings must explicitly warn about .htm, .html, .webp remaining under DoubaoHTM.<SUFFIX>
            Assert.Contains(plan.ResidualRoutes, r => r.Extension == ".htm" && r.RemainingProgId.StartsWith("DoubaoHTM."));
            Assert.Contains(plan.ResidualRoutes, r => r.Extension == ".html" && r.RemainingProgId.StartsWith("DoubaoHTM."));
            Assert.Contains(plan.ResidualRoutes, r => r.Extension == ".webp" && r.RemainingProgId.StartsWith("DoubaoHTM."));

            // PlanId is deterministic on identical snapshot + selection
            CleanupPlan plan2 = planner.BuildPlan(snap, recommended);
            Assert.Equal(plan.PlanId, plan2.PlanId);
        }

        [Fact]
        public void WorkBuddyMarker_DetectsVersionMismatchAndLegacy8SegmentFormatWithoutForging()
        {
            var fx = new GoldenR1R2Fixture();
            // Replace marker with old 8-segment format (WorkBuddyGuard v2.2.0 drift scenario)
            string old8Seg = @"v9:win32:5.11.3:D:\Apps\WorkBuddy\WorkBuddy.exe:WorkBuddy:user:1796234242000:doc,docx,md";
            fx.FileSystem.SeedFile(
                fx.Env.UserProfilePath + @"\.workbuddy\settings.json",
                "{ \"officeFileAssociationsRepairMarker\": \"" + old8Seg.Replace("\\", "\\\\") + "\" }");
            fx.FileSystem.ResetCounters();

            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();

            Assert.Equal(MarkerMatchStatus.Mismatch, snap.WorkBuddyMarker.Status);
            Assert.Equal(8, snap.WorkBuddyMarker.SegmentCount);
            Assert.True(snap.WorkBuddyMarker.MismatchReasons.Count >= 2);
            Assert.Equal(0, fx.FileSystem.WriteCount); // Never writes/forges marker!
        }

        [Fact]
        public void OwnershipValidator_RejectsPrefixLookalikeInstallPaths()
        {
            Assert.True(OwnershipValidator.IsExecutableUnderInstallRoot(
                @"D:\Apps\WorkBuddy\WorkBuddy.exe", @"D:\Apps\WorkBuddy", "WorkBuddy.exe"));
            Assert.False(OwnershipValidator.IsExecutableUnderInstallRoot(
                @"D:\Apps\WorkBuddyFake\WorkBuddy.exe", @"D:\Apps\WorkBuddy", "WorkBuddy.exe"));
            Assert.False(OwnershipValidator.IsExecutableUnderInstallRoot(
                @"D:\Apps\DoubaoEvil\app\Doubao.exe", @"D:\Apps\Doubao", "Doubao.exe"));

            var fx = new GoldenR1R2Fixture();
            // Tamper WorkBuddy.txt command to point to a lookalike directory
            fx.Registry.SeedStringValue(
                RegistryHiveKind.CurrentUser,
                @"Software\Classes\WorkBuddy.txt\shell\open\command",
                string.Empty,
                "\"D:\\Apps\\WorkBuddyFake\\WorkBuddy.exe\" \"%1\"");

            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();

            var txtRoute = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".txt");
            Assert.False(txtRoute.OwnershipVerified);

            var planner = new CleanupPlanner();
            var plan = planner.BuildPlan(snap, new[] { txtRoute.RouteId });
            Assert.Empty(plan.Operations);
            Assert.Single(plan.SkippedRoutes);
        }

        [Fact]
        public void Discovery_PreservesDistinct32BitRedirectedValuesWhileDeduplicatingSharedViews()
        {
            var fx = new GoldenR1R2Fixture();
            // Inject a distinct 32-bit value for .txt OpenWithProgids (different bytes from 64-bit)
            fx.Registry.SeedStringValue(
                RegistryHiveKind.CurrentUser,
                @"Software\Classes\.txt\OpenWithProgids",
                "WorkBuddy.txt",
                "32bit-distinct-marker",
                distinct32View: true);

            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();

            var txtRoute = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".txt");
            var owpAds = txtRoute.Advertisements.Where(a => a.SlotKind == AdvertisementSlotKind.OpenWithProgids).ToList();
            Assert.Equal(2, owpAds.Count);
            Assert.Contains(owpAds, a => a.Snapshot.View == RegistryViewKind.Registry64);
            Assert.Contains(owpAds, a => a.Snapshot.View == RegistryViewKind.Registry32);
        }

        [Fact]
        public void ReadOnlyDiagnostics_DetectsContextMenusHklmLegacyAndShellExt()
        {
            var fx = new GoldenR1R2Fixture();
            // Inject dormant/active context menu, HKLM entry, and legacy .md Markdown_backup
            fx.Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\*\shellex\ContextMenuHandlers\Doubao Context Menu", string.Empty, "{11111111-2222-3333-4444-555555555555}");
            fx.Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\CLSID\{11111111-2222-3333-4444-555555555555}\InprocServer32", string.Empty, @"D:\Apps\Doubao\app\shellext.dll");
            fx.Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\.md", "Markdown_backup", "VSCode.md");
            fx.Registry.SeedStringValue(RegistryHiveKind.LocalMachine, @"Software\RegisteredApplications", "WorkBuddy", @"Software\Classes\WorkBuddy.Capabilities");

            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();

            Assert.Contains(snap.Findings, f => f.Category == "ContextMenu" && f.ProductId == ProductIds.Doubao);
            Assert.Contains(snap.Findings, f => f.Category == "Legacy" && f.Location.Contains("Markdown_backup"));
            Assert.Contains(snap.Findings, f => f.Category == "HKLM" && f.ProductId == ProductIds.WorkBuddy);
            Assert.Contains(snap.Findings, f => f.Category == "ShareTarget" && f.ProductId == ProductIds.WorkBuddy);
            Assert.Contains(snap.Findings, f => f.Category == "RemoteState" && f.ProductId == ProductIds.Doubao);
            Assert.Contains(snap.Findings, f => f.Category == "ShellExt" && f.ProductId == ProductIds.Doubao);
        }

        [Fact]
        public void CliRunner_ScanDryRunAndExportReport_PerformZeroWritesAndRedactPaths()
        {
            var fx = new GoldenR1R2Fixture();
            var stdout = new StringWriter();
            var stderr = new StringWriter();

            int rc1 = CliRunner.Run(new[] { "--scan", "--dry-run" }, fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env, stdout, stderr);
            Assert.Equal(0, rc1);
            Assert.Equal(0, fx.Registry.WriteOperationCount);
            Assert.Equal(0, fx.FileSystem.WriteCount);
            Assert.Contains("Total=71 routes", stdout.ToString());
            Assert.Contains("DistinctExts=53", stdout.ToString());

            string exportFile = @"C:\Temp\report.json";
            int rc2 = CliRunner.Run(new[] { "--export-report", exportFile }, fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env, stdout, stderr);
            Assert.Equal(0, rc2);
            Assert.Equal(0, fx.Registry.WriteOperationCount);
            Assert.True(fx.FileSystem.FileExists(exportFile));

            string exported = fx.FileSystem.ReadAllText(exportFile);
            Assert.DoesNotContain(fx.Env.UserProfilePath, exported, StringComparison.OrdinalIgnoreCase);
            Assert.DoesNotContain(fx.Env.CurrentUserSid, exported, StringComparison.OrdinalIgnoreCase);
            Assert.Contains("%USERPROFILE%", exported);
        }
    }
}
