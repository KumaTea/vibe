using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Discovery;
using AppAssocGuard.Core.Journal;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Planning;

namespace AppAssocGuard
{
    /// <summary>
    /// Strictly read-only CLI entrypoint (--scan, --dry-run, --export-report, --json).
    /// Never modifies registry or invokes SHChangeNotify.
    /// </summary>
    public static class CliRunner
    {
        public static int Run(
            string[] args,
            IRegistryStore registry,
            IFileSystem fs,
            IProcessChecker processChecker,
            IAssociationQuery assocQuery,
            IEnvironmentContext env,
            TextWriter stdout,
            TextWriter stderr)
        {
            bool scan = false;
            bool dryRun = false;
            bool jsonOut = false;
            bool showHelp = false;
            string exportPath = null;
            string productFilter = ProductIds.All;

            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i];
                if (a.Equals("--help", StringComparison.OrdinalIgnoreCase) || a.Equals("-h", StringComparison.OrdinalIgnoreCase) || a.Equals("/?", StringComparison.Ordinal))
                {
                    showHelp = true;
                }
                else if (a.Equals("--scan", StringComparison.OrdinalIgnoreCase))
                {
                    scan = true;
                }
                else if (a.Equals("--dry-run", StringComparison.OrdinalIgnoreCase))
                {
                    dryRun = true;
                }
                else if (a.Equals("--json", StringComparison.OrdinalIgnoreCase))
                {
                    jsonOut = true;
                }
                else if (a.Equals("--export", StringComparison.OrdinalIgnoreCase) || a.Equals("--export-report", StringComparison.OrdinalIgnoreCase))
                {
                    if (i + 1 >= args.Length)
                    {
                        stderr.WriteLine("Error: " + a + " requires a destination file path.");
                        return 2;
                    }
                    exportPath = args[++i];
                    scan = true;
                }
                else if (a.Equals("--product", StringComparison.OrdinalIgnoreCase))
                {
                    if (i + 1 >= args.Length)
                    {
                        stderr.WriteLine("Error: --product requires one of: all, workbuddy, doubao.");
                        return 2;
                    }
                    productFilter = args[++i].ToLowerInvariant();
                }
                else
                {
                    stderr.WriteLine("Unknown argument: " + a);
                    PrintHelp(stderr);
                    return 2;
                }
            }

            if (showHelp || (!scan && !dryRun && string.IsNullOrEmpty(exportPath)))
            {
                PrintHelp(stdout);
                return 0;
            }

            var builder = new AssociationGraphBuilder(registry, fs, processChecker, assocQuery, env);
            ScanSnapshot snapshot = builder.Scan();

            CleanupPlan plan = null;
            if (dryRun)
            {
                var planner = new CleanupPlanner();
                var recommendedIds = CleanupPlanner.GetDefaultRecommendedRouteIds(snapshot, productFilter);
                plan = planner.BuildPlan(snapshot, recommendedIds);
            }

            if (!string.IsNullOrEmpty(exportPath))
            {
                string reportJson = ReportExporter.BuildRedactedJsonReport(snapshot, plan, env);
                fs.WriteAllTextAtomic(exportPath, reportJson);
                stdout.WriteLine("Exported redacted read-only report to: " + exportPath);
            }

            if (jsonOut)
            {
                stdout.WriteLine(ReportExporter.BuildRedactedJsonReport(snapshot, plan, env));
                return 0;
            }

            PrintHumanSummary(snapshot, plan, productFilter, stdout);
            return 0;
        }

        private static void PrintHumanSummary(ScanSnapshot snapshot, CleanupPlan plan, string productFilter, TextWriter stdout)
        {
            var routes = productFilter == ProductIds.All
                ? snapshot.Routes
                : snapshot.Routes.Where(r => string.Equals(r.ProductId, productFilter, StringComparison.OrdinalIgnoreCase)).ToList();

            int distinctExts = routes.Select(r => r.Extension).Distinct(StringComparer.OrdinalIgnoreCase).Count();
            int wbCount = routes.Count(r => r.ProductId == ProductIds.WorkBuddy);
            int dbCount = routes.Count(r => r.ProductId == ProductIds.Doubao);
            int dbDistinctExts = routes.Where(r => r.ProductId == ProductIds.Doubao)
                .Select(r => r.Extension).Distinct(StringComparer.OrdinalIgnoreCase).Count();
            int blocked = routes.Count(r => r.IsBlockedByCurrentDefault);
            int fallbackDefaults = routes.Count(r => r.DefaultOwnership == DefaultOwnershipKind.ImplicitSoleFallback);
            int totalSlots = routes.Sum(r => r.Advertisements.Count);

            stdout.WriteLine("============================================================");
            stdout.WriteLine(Strings.CliBanner);
            stdout.WriteLine("============================================================");
            stdout.WriteLine("OS       : " + snapshot.OsVersion);
            stdout.WriteLine("RuleVer  : " + snapshot.RuleVersion);
            stdout.WriteLine("Scanned  : " + snapshot.ScannedAtUtc.ToString("O"));
            stdout.WriteLine();

            foreach (var kv in snapshot.Products)
            {
                var p = kv.Value;
                stdout.WriteLine(string.Format("[Product] {0,-10} Installed={1,-5} Version={2,-12} Suffix={3}",
                    p.DisplayName,
                    p.IsInstalled,
                    p.ActiveVersion ?? "-",
                    p.DynamicBrowserSuffix ?? "-"));
            }

            if (snapshot.WorkBuddyMarker != null && snapshot.WorkBuddyMarker.Status != MarkerMatchStatus.NotApplicable)
            {
                stdout.WriteLine(string.Format("[Marker]  WorkBuddy Status={0} Segments={1} Version={2} Exts={3}",
                    snapshot.WorkBuddyMarker.Status,
                    snapshot.WorkBuddyMarker.SegmentCount,
                    snapshot.WorkBuddyMarker.MarkerAppVersion ?? "-",
                    snapshot.WorkBuddyMarker.MarkerExtensions.Count));
            }

            stdout.WriteLine();
            stdout.WriteLine(string.Format("Routes Summary: Total={0} routes | DistinctExts={1} | PhysicalValues={2} | ExplicitBlocked={3} | ImplicitFallback={4}",
                routes.Count, distinctExts, totalSlots, blocked, fallbackDefaults));
            stdout.WriteLine(string.Format("  - WorkBuddy : {0} routes", wbCount));
            stdout.WriteLine(string.Format("  - Doubao    : {0} routes ({1} distinct extensions)", dbCount, dbDistinctExts));

            var dualExts = routes.Where(r => r.HasDualRouteInSameProduct)
                .Select(r => r.Extension)
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .OrderBy(x => x, StringComparer.OrdinalIgnoreCase)
                .ToList();
            if (dualExts.Count > 0)
            {
                stdout.WriteLine("  - Same-Product Dual Routes: " + string.Join(", ", dualExts));
            }

            if (snapshot.RunningTargetProcesses.Count > 0)
            {
                stdout.WriteLine("Running Target Processes: " +
                    string.Join(", ", snapshot.RunningTargetProcesses.Select(p => p.ProcessName + " (PID " + p.Pid + ")")));
            }
            else
            {
                stdout.WriteLine("Running Target Processes: None");
            }

            stdout.WriteLine();
            stdout.WriteLine("By ProgID:");
            foreach (var grp in routes.GroupBy(r => r.ProgId, StringComparer.OrdinalIgnoreCase)
                                      .OrderBy(g => g.Key, StringComparer.OrdinalIgnoreCase))
            {
                var exts = grp.Select(x => x.Extension).OrderBy(x => x, StringComparer.OrdinalIgnoreCase);
                stdout.WriteLine(string.Format("  {0,-42} ({1,2}): {2}", grp.Key, grp.Count(), string.Join(" ", exts)));
            }

            stdout.WriteLine();
            stdout.WriteLine("Read-Only Findings (" + snapshot.Findings.Count + "):");
            foreach (var f in snapshot.Findings)
            {
                stdout.WriteLine(string.Format("  [{0}/{1}] {2} — {3}", f.Category, f.Severity, f.Title, f.Detail));
            }

            if (plan != null)
            {
                stdout.WriteLine();
                stdout.WriteLine("------------------------------------------------------------");
                stdout.WriteLine("Dry-Run Plan: " + plan.PlanId);
                stdout.WriteLine("  Planned DeleteValue Operations : " + plan.Operations.Count);
                stdout.WriteLine("  Skipped Routes                 : " + plan.SkippedRoutes.Count);
                stdout.WriteLine("  Residual Route Warnings        : " + plan.ResidualRoutes.Count);
                foreach (var res in plan.ResidualRoutes)
                {
                    stdout.WriteLine("    * " + res.Message);
                }
            }
        }

        private static void PrintHelp(TextWriter writer)
        {
            writer.WriteLine(Strings.CliHelpHeader);
            writer.WriteLine("Usage:");
            writer.WriteLine("  HarnessCleaner.exe                          Launch WinForms GUI (read-only scan on startup)");
            writer.WriteLine("  HarnessCleaner.exe --scan [--json]          Run strictly read-only scan and print report");
            writer.WriteLine("  HarnessCleaner.exe --dry-run [--json]       Run read-only scan + preview recommended cleanup plan");
            writer.WriteLine("  HarnessCleaner.exe --export-report <file>   Export redacted read-only diagnostic JSON report");
            writer.WriteLine("  Options: --product <all|workbuddy|doubao>");
        }
    }
}
