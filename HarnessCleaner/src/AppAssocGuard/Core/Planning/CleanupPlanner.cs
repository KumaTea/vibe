using System;
using System.Collections.Generic;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using AppAssocGuard.Core.Json;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Rules;

namespace AppAssocGuard.Core.Planning
{
    public sealed class CleanupPlanner
    {
        public CleanupPlan BuildPlan(ScanSnapshot snapshot, IEnumerable<string> selectedRouteIds)
        {
            if (snapshot == null) throw new ArgumentNullException(nameof(snapshot));

            var selectedSet = new HashSet<string>(
                selectedRouteIds ?? Enumerable.Empty<string>(),
                StringComparer.OrdinalIgnoreCase);

            var plan = new CleanupPlan
            {
                CreatedAtUtc = snapshot.ScannedAtUtc,
                UserSid = snapshot.UserSid,
                MachineName = snapshot.MachineName,
                RuleVersion = snapshot.RuleVersion,
                ToolVersion = snapshot.ToolVersion,
                WorkBuddyRawMarkerAtScan = snapshot.WorkBuddyMarker?.RawMarker
            };

            foreach (var kv in snapshot.Products)
            {
                if (kv.Value != null)
                {
                    plan.ProductVersions[kv.Key] = kv.Value.ActiveVersion ?? (kv.Value.IsInstalled ? "installed-unknown-version" : "not-installed");
                }
            }

            var candidateOps = new List<PlannedOperation>();
            var dedupeKeys = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var effectivelyCleanedRouteIds = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var affectedExtensions = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            foreach (AssociationRoute route in snapshot.Routes)
            {
                if (!selectedSet.Contains(route.RouteId)) continue;

                if (route.IsBlockedByCurrentDefault)
                {
                    plan.SkippedRoutes.Add(new SkippedRouteNotice
                    {
                        RouteId = route.RouteId,
                        Extension = route.Extension,
                        ProgId = route.ProgId,
                        Reason = route.BlockReason
                    });
                    continue;
                }

                if (!route.OwnershipVerified)
                {
                    plan.SkippedRoutes.Add(new SkippedRouteNotice
                    {
                        RouteId = route.RouteId,
                        Extension = route.Extension,
                        ProgId = route.ProgId,
                        Reason = "归属未验证: " + route.OwnershipReason
                    });
                    continue;
                }

                bool anyAddedForRoute = false;
                foreach (PhysicalAdvertisement ad in route.Advertisements)
                {
                    RegistryValueSnapshot snap = ad.Snapshot;
                    if (snap == null || !snap.KeyExists || !snap.ValueExists) continue;

                    var safety = ProtectedPathDenylist.ValidateValueMutation(snap.Hive, snap.SubKeyPath, snap.ValueName);
                    if (!safety.IsAllowed)
                    {
                        plan.SkippedRoutes.Add(new SkippedRouteNotice
                        {
                            RouteId = route.RouteId,
                            Extension = route.Extension,
                            ProgId = route.ProgId,
                            Reason = "安全策略拦截: " + safety.DenialReason
                        });
                        continue;
                    }

                    string dedupeKey = snap.Hive + "|" + snap.View + "|" + snap.SubKeyPath + "|" + snap.ValueName;
                    if (!dedupeKeys.Add(dedupeKey)) continue;

                    candidateOps.Add(new PlannedOperation
                    {
                        RouteId = route.RouteId,
                        ProductId = route.ProductId,
                        GroupId = route.GroupId,
                        Extension = route.Extension,
                        ProgId = route.ProgId,
                        SlotKind = ad.SlotKind,
                        Preimage = snap,
                        Rationale = BuildRationale(route, ad)
                    });
                    anyAddedForRoute = true;
                }

                if (anyAddedForRoute)
                {
                    effectivelyCleanedRouteIds.Add(route.RouteId);
                    affectedExtensions.Add(route.Extension);
                }
            }

            // Order deterministically from advertisement edges inward:
            // 1. OpenWithProgids -> 2. SupportedTypes -> 3. Capabilities\FileAssociations
            var ordered = candidateOps
                .OrderBy(o => (int)o.SlotKind)
                .ThenBy(o => o.ProductId, StringComparer.OrdinalIgnoreCase)
                .ThenBy(o => o.Extension, StringComparer.OrdinalIgnoreCase)
                .ThenBy(o => o.ProgId, StringComparer.OrdinalIgnoreCase)
                .ThenBy(o => o.Preimage.SubKeyPath, StringComparer.OrdinalIgnoreCase)
                .ThenBy(o => o.Preimage.ValueName, StringComparer.OrdinalIgnoreCase)
                .ThenBy(o => (int)o.Preimage.View)
                .ToList();

            for (int i = 0; i < ordered.Count; i++)
            {
                ordered[i].Sequence = i + 1;
                ordered[i].OperationId = "OP-" + (i + 1).ToString("D4");
            }
            plan.Operations.AddRange(ordered);

            // Compute residual routes for every affected extension so user is explicitly warned about dual routes
            foreach (string ext in affectedExtensions.OrderBy(x => x, StringComparer.OrdinalIgnoreCase))
            {
                foreach (AssociationRoute other in snapshot.Routes)
                {
                    if (!string.Equals(other.Extension, ext, StringComparison.OrdinalIgnoreCase)) continue;
                    if (effectivelyCleanedRouteIds.Contains(other.RouteId)) continue;

                    plan.ResidualRoutes.Add(new ResidualRouteNotice
                    {
                        Extension = ext,
                        RemainingRouteId = other.RouteId,
                        RemainingProductId = other.ProductId,
                        RemainingGroupDisplayName = other.GroupDisplayName,
                        RemainingProgId = other.ProgId,
                        Message = "残余路由提醒：" + ext + " 仍保留 " + other.ProductDisplayName +
                                  " [" + other.GroupDisplayName + "] (" + other.ProgId + ")，打开方式列表可能仍可见该项。"
                    });
                }
            }

            plan.PlanId = ComputeDeterministicPlanId(plan);
            return plan;
        }

        public static IEnumerable<string> GetDefaultRecommendedRouteIds(ScanSnapshot snapshot, string productFilter = ProductIds.All)
        {
            if (snapshot == null) yield break;
            foreach (var r in snapshot.Routes)
            {
                if (!string.Equals(productFilter, ProductIds.All, StringComparison.OrdinalIgnoreCase) &&
                    !string.Equals(r.ProductId, productFilter, StringComparison.OrdinalIgnoreCase))
                {
                    continue;
                }
                if (r.PreselectedByDefault && r.OwnershipVerified && !r.IsBlockedByCurrentDefault)
                {
                    yield return r.RouteId;
                }
            }
        }

        private static string BuildRationale(AssociationRoute route, PhysicalAdvertisement ad)
        {
            switch (ad.SlotKind)
            {
                case AdvertisementSlotKind.OpenWithProgids:
                    return "清理 " + route.ProductDisplayName + " 在 " + route.Extension + " OpenWithProgids 中的广告值 " + route.ProgId;
                case AdvertisementSlotKind.SupportedTypes:
                    return "清理 WorkBuddy.exe SupportedTypes 中的扩展名声明 " + route.Extension;
                case AdvertisementSlotKind.CapabilitiesFileAssociations:
                    return "清理 " + route.ProductDisplayName + " Capabilities\\FileAssociations 中的 " + route.Extension;
                default:
                    return "清理已验证关联广告值";
            }
        }

        private static string ComputeDeterministicPlanId(CleanupPlan plan)
        {
            var opsList = new List<object>();
            foreach (var op in plan.Operations)
            {
                opsList.Add(new Dictionary<string, object>
                {
                    { "hive", op.Preimage.Hive.ToString() },
                    { "view", op.Preimage.View.ToString() },
                    { "subKeyPath", op.Preimage.SubKeyPath },
                    { "valueName", op.Preimage.ValueName ?? string.Empty },
                    { "kind", op.Preimage.Kind.ToString() },
                    { "rawBase64", op.Preimage.RawBytes != null ? Convert.ToBase64String(op.Preimage.RawBytes) : string.Empty }
                });
            }

            var payload = new Dictionary<string, object>
            {
                { "userSid", plan.UserSid ?? string.Empty },
                { "machineName", plan.MachineName ?? string.Empty },
                { "ruleVersion", plan.RuleVersion ?? string.Empty },
                { "operations", opsList }
            };

            string canonical = StrictJson.Serialize(payload, indented: false);
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(Encoding.UTF8.GetBytes(canonical));
                return "PLAN-" + BitConverter.ToString(hash).Replace("-", string.Empty).Substring(0, 16);
            }
        }
    }
}
