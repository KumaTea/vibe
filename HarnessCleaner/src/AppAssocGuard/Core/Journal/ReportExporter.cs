using System;
using System.Collections.Generic;
using System.Linq;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Json;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Journal
{
    public static class ReportExporter
    {
        public static string BuildRedactedJsonReport(ScanSnapshot snapshot, CleanupPlan optionalPlan, IEnvironmentContext env)
        {
            string userProfile = env?.UserProfilePath;
            string machine = env?.MachineName;
            string userSid = env?.CurrentUserSid;

            Func<string, string> redact = s => RedactText(s, userProfile, machine, userSid);

            var productsObj = new Dictionary<string, object>();
            foreach (var kv in snapshot.Products)
            {
                var p = kv.Value;
                productsObj[kv.Key] = new Dictionary<string, object>
                {
                    { "displayName", p.DisplayName },
                    { "isInstalled", p.IsInstalled },
                    { "activeVersion", p.ActiveVersion },
                    { "installRoot", redact(p.InstallRoot) },
                    { "executablePath", redact(p.ExecutablePath) },
                    { "dynamicBrowserSuffix", p.DynamicBrowserSuffix },
                    { "detectionNotes", p.DetectionNotes.Select(redact).ToList() }
                };
            }

            var routesList = new List<object>();
            foreach (var r in snapshot.Routes)
            {
                var ads = new List<object>();
                foreach (var ad in r.Advertisements)
                {
                    ads.Add(new Dictionary<string, object>
                    {
                        { "slot", ad.SlotKind.ToString() },
                        { "hive", RegistryValueSnapshot.FormatHivePrefix(ad.Snapshot.Hive) },
                        { "view", ad.Snapshot.View.ToString() },
                        { "subKeyPath", ad.Snapshot.SubKeyPath },
                        { "valueName", ad.Snapshot.ValueName },
                        { "kind", ad.Snapshot.Kind.ToString() },
                        { "displayValue", redact(ad.Snapshot.DisplayValue) },
                        { "sharedAcrossViews", ad.SharedAcrossViews }
                    });
                }

                routesList.Add(new Dictionary<string, object>
                {
                    { "routeId", r.RouteId },
                    { "productId", r.ProductId },
                    { "groupId", r.GroupId },
                    { "groupDisplayName", r.GroupDisplayName },
                    { "preselectedByDefault", r.PreselectedByDefault },
                    { "extension", r.Extension },
                    { "progId", r.ProgId },
                    { "ownershipVerified", r.OwnershipVerified },
                    { "ownershipReason", redact(r.OwnershipReason) },
                    { "defaultOwnership", r.DefaultOwnership.ToString() },
                    { "isBlockedByCurrentDefault", r.IsBlockedByCurrentDefault },
                    { "blockReason", redact(r.BlockReason) },
                    { "hasDualRouteInSameProduct", r.HasDualRouteInSameProduct },
                    { "hasCrossProductOverlap", r.HasCrossProductOverlap },
                    { "effectiveProgId", r.EffectiveAssociation?.EffectiveProgId },
                    { "effectiveExecutable", redact(r.EffectiveAssociation?.EffectiveExecutable) },
                    { "advertisements", ads }
                });
            }

            var findingsList = new List<object>();
            foreach (var f in snapshot.Findings)
            {
                findingsList.Add(new Dictionary<string, object>
                {
                    { "category", f.Category },
                    { "productId", f.ProductId },
                    { "severity", f.Severity },
                    { "title", f.Title },
                    { "location", redact(f.Location) },
                    { "detail", redact(f.Detail) }
                });
            }

            var root = new Dictionary<string, object>
            {
                { "reportType", "AppAssocGuard-ReadOnlyDiagnosticReport" },
                { "redacted", true },
                { "scannedAtUtc", snapshot.ScannedAtUtc.ToString("O") },
                { "toolVersion", snapshot.ToolVersion },
                { "ruleVersion", snapshot.RuleVersion },
                { "osVersion", snapshot.OsVersion },
                { "osBuild", snapshot.OsBuild },
                { "summary", new Dictionary<string, object>
                    {
                        { "totalRoutes", snapshot.Routes.Count },
                        { "distinctExtensions", snapshot.Routes.Select(r => r.Extension).Distinct(StringComparer.OrdinalIgnoreCase).Count() },
                        { "workBuddyRoutes", snapshot.Routes.Count(r => r.ProductId == ProductIds.WorkBuddy) },
                        { "doubaoRoutes", snapshot.Routes.Count(r => r.ProductId == ProductIds.Doubao) },
                        { "blockedByDefaultRoutes", snapshot.Routes.Count(r => r.IsBlockedByCurrentDefault) },
                        { "implicitFallbackDefaultRoutes", snapshot.Routes.Count(r => r.DefaultOwnership == DefaultOwnershipKind.ImplicitSoleFallback) },
                        { "runningTargetProcesses", snapshot.RunningTargetProcesses.Select(p => p.ProcessName + " (PID " + p.Pid + ")").ToList() }
                    }
                },
                { "products", productsObj },
                { "workBuddyMarker", snapshot.WorkBuddyMarker == null ? null : new Dictionary<string, object>
                    {
                        { "status", snapshot.WorkBuddyMarker.Status.ToString() },
                        { "segmentCount", snapshot.WorkBuddyMarker.SegmentCount },
                        { "schemaPrefix", snapshot.WorkBuddyMarker.SchemaPrefix },
                        { "markerAppVersion", snapshot.WorkBuddyMarker.MarkerAppVersion },
                        { "markerScope", snapshot.WorkBuddyMarker.MarkerScope },
                        { "markerExtensionsCount", snapshot.WorkBuddyMarker.MarkerExtensions.Count },
                        { "mismatchReasons", snapshot.WorkBuddyMarker.MismatchReasons.Select(redact).ToList() },
                        { "advice", snapshot.WorkBuddyMarker.Advice }
                    }
                },
                { "routes", routesList },
                { "findings", findingsList }
            };

            if (optionalPlan != null)
            {
                root["dryRunPlan"] = new Dictionary<string, object>
                {
                    { "planId", optionalPlan.PlanId },
                    { "operationCount", optionalPlan.Operations.Count },
                    { "residualRouteCount", optionalPlan.ResidualRoutes.Count },
                    { "skippedRouteCount", optionalPlan.SkippedRoutes.Count },
                    { "residualRoutes", optionalPlan.ResidualRoutes.Select(x => x.Message).ToList() }
                };
            }

            return StrictJson.Serialize(root, indented: true);
        }

        private static string RedactText(string input, string userProfile, string machineName, string userSid)
        {
            if (string.IsNullOrEmpty(input)) return input;
            string s = input;
            if (!string.IsNullOrEmpty(userProfile))
            {
                s = ReplaceCaseInsensitive(s, userProfile, "%USERPROFILE%");
            }
            if (!string.IsNullOrEmpty(userSid))
            {
                s = ReplaceCaseInsensitive(s, userSid, "<USER_SID>");
            }
            if (!string.IsNullOrEmpty(machineName) && machineName.Length >= 3)
            {
                s = ReplaceCaseInsensitive(s, machineName, "<MACHINE>");
            }
            return s;
        }

        private static string ReplaceCaseInsensitive(string text, string search, string replacement)
        {
            int idx = text.IndexOf(search, StringComparison.OrdinalIgnoreCase);
            if (idx < 0) return text;
            var sb = new System.Text.StringBuilder();
            int prev = 0;
            while (idx >= 0)
            {
                sb.Append(text, prev, idx - prev);
                sb.Append(replacement);
                prev = idx + search.Length;
                idx = text.IndexOf(search, prev, StringComparison.OrdinalIgnoreCase);
            }
            sb.Append(text, prev, text.Length - prev);
            return sb.ToString();
        }
    }
}
