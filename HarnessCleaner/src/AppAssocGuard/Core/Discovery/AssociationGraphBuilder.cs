using System;
using System.Collections.Generic;
using System.Linq;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Rules;

namespace AppAssocGuard.Core.Discovery
{
    /// <summary>
    /// Pure read-only discovery orchestrator. Never modifies registry, files, or calls SHChangeNotify.
    /// </summary>
    public sealed class AssociationGraphBuilder
    {
        private readonly IRegistryStore _registry;
        private readonly IFileSystem _fs;
        private readonly IProcessChecker _processChecker;
        private readonly IAssociationQuery _assocQuery;
        private readonly IEnvironmentContext _env;
        private readonly IReadOnlyList<IProductAdapter> _adapters;

        public AssociationGraphBuilder(
            IRegistryStore registry,
            IFileSystem fs,
            IProcessChecker processChecker,
            IAssociationQuery assocQuery,
            IEnvironmentContext env,
            IEnumerable<IProductAdapter> adapters = null)
        {
            _registry = registry ?? throw new ArgumentNullException(nameof(registry));
            _fs = fs ?? throw new ArgumentNullException(nameof(fs));
            _processChecker = processChecker ?? throw new ArgumentNullException(nameof(processChecker));
            _assocQuery = assocQuery ?? throw new ArgumentNullException(nameof(assocQuery));
            _env = env ?? throw new ArgumentNullException(nameof(env));
            _adapters = adapters != null
                ? adapters.ToList()
                : new List<IProductAdapter> { new WorkBuddyAdapter(), new DoubaoAdapter() };
        }

        public ScanSnapshot Scan()
        {
            var snapshot = new ScanSnapshot
            {
                ScannedAtUtc = _env.UtcNow,
                MachineName = _env.MachineName,
                UserSid = _env.CurrentUserSid,
                OsVersion = _env.OsVersionString,
                OsBuild = _env.OsBuildNumber
            };

            var processNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            foreach (IProductAdapter adapter in _adapters)
            {
                foreach (string p in adapter.TargetProcessNames)
                {
                    processNames.Add(p);
                }

                AdapterScanResult res = adapter.Scan(_registry, _fs, _env);
                snapshot.Products[adapter.ProductId] = res.InstallInfo;
                if (res.WorkBuddyMarker != null)
                {
                    snapshot.WorkBuddyMarker = res.WorkBuddyMarker;
                }
                snapshot.Routes.AddRange(res.Routes);
                snapshot.Findings.AddRange(res.Findings);
                snapshot.Warnings.AddRange(res.Warnings);
            }

            // Running target processes (read-only)
            var running = _processChecker.GetRunningProcesses(processNames);
            if (running != null)
            {
                snapshot.RunningTargetProcesses.AddRange(running);
            }

            // 9 standard Explorer context menu locations (read-only)
            snapshot.Findings.AddRange(ShellContextMenuScanner.Scan(_registry));

            // Cross-check effective default handlers via AssocQueryStringW + read-only UserChoice/UserChoiceLatest
            EvaluateEffectiveDefaults(snapshot);

            // Detect dual routes (same product, e.g. Doubao .htm/.html/.webp) and cross-product overlaps
            AnnotateOverlappingRoutes(snapshot);

            return snapshot;
        }

        private void EvaluateEffectiveDefaults(ScanSnapshot snapshot)
        {
            var distinctExts = snapshot.Routes
                .Select(r => r.Extension)
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .ToList();

            var effMap = new Dictionary<string, EffectiveAssociationInfo>(StringComparer.OrdinalIgnoreCase);

            foreach (string ext in distinctExts)
            {
                EffectiveAssociationInfo info = _assocQuery.QueryEffectiveFileHandler(ext) ?? new EffectiveAssociationInfo
                {
                    Extension = ext,
                    QuerySucceeded = false,
                    QueryError = "IAssociationQuery returned null."
                };

                // Also read UserChoice / UserChoiceLatest and direct extension (Default) values (strictly read-only!)
                string ucBase = @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\" + ext;
                info.UserChoiceProgId = RegistryReadHelper.ReadFirstExistingValue(
                    _registry, RegistryHiveKind.CurrentUser, ucBase + @"\UserChoice", "ProgId")?.GetStringValueOrNull();
                info.UserChoiceLatestProgId = RegistryReadHelper.ReadFirstExistingValue(
                    _registry, RegistryHiveKind.CurrentUser, ucBase + @"\UserChoiceLatest\ProgId", "ProgId")?.GetStringValueOrNull();
                info.DirectHkcuDefaultProgId = RegistryReadHelper.ReadFirstExistingValue(
                    _registry, RegistryHiveKind.CurrentUser, @"Software\Classes\" + ext, string.Empty)?.GetStringValueOrNull();
                info.DirectHklmDefaultProgId = RegistryReadHelper.ReadFirstExistingValue(
                    _registry, RegistryHiveKind.LocalMachine, @"Software\Classes\" + ext, string.Empty)?.GetStringValueOrNull();

                effMap[ext] = info;
            }

            foreach (AssociationRoute route in snapshot.Routes)
            {
                if (!effMap.TryGetValue(route.Extension, out EffectiveAssociationInfo eff)) continue;
                route.EffectiveAssociation = eff;

                IProductAdapter adapter = _adapters.FirstOrDefault(
                    a => string.Equals(a.ProductId, route.ProductId, StringComparison.OrdinalIgnoreCase));
                snapshot.Products.TryGetValue(route.ProductId, out ProductInstallInfo install);

                if (adapter == null) continue;

                // 1) Explicit default (UserChoiceLatest / UserChoice / direct extension Default) => STRICTLY BLOCK!
                string explicitEvidence = null;
                if (adapter.IsProgIdOwnedByProduct(eff.UserChoiceLatestProgId, install))
                {
                    explicitEvidence = "UserChoiceLatest=" + eff.UserChoiceLatestProgId;
                }
                else if (adapter.IsProgIdOwnedByProduct(eff.UserChoiceProgId, install))
                {
                    explicitEvidence = "UserChoice=" + eff.UserChoiceProgId;
                }
                else if (adapter.IsProgIdOwnedByProduct(eff.DirectHkcuDefaultProgId, install))
                {
                    explicitEvidence = @"HKCU\Software\Classes\" + route.Extension + " (Default)=" + eff.DirectHkcuDefaultProgId;
                }
                else if (adapter.IsProgIdOwnedByProduct(eff.DirectHklmDefaultProgId, install))
                {
                    explicitEvidence = @"HKLM\Software\Classes\" + route.Extension + " (Default)=" + eff.DirectHklmDefaultProgId;
                }

                if (explicitEvidence != null)
                {
                    route.DefaultOwnership = DefaultOwnershipKind.ExplicitDefault;
                    route.IsBlockedByCurrentDefault = true;
                    route.BlockReason = "该扩展名已被显式设为 " + route.ProductDisplayName +
                                        " 默认打开（" + explicitEvidence + "），已阻止清理。请先通过 Windows 默认应用设置切换后重新扫描。";
                    continue;
                }

                // 2) Implicit sole-candidate fallback (AssocQueryStringW resolves to target ONLY because no other app handles this ext)
                if (adapter.IsProgIdOwnedByProduct(eff.EffectiveProgId, install) ||
                    adapter.IsExecutableOwnedByProduct(eff.EffectiveExecutable, install))
                {
                    route.DefaultOwnership = DefaultOwnershipKind.ImplicitSoleFallback;
                    route.IsBlockedByCurrentDefault = false;
                    route.BlockReason = null;
                }
                else
                {
                    route.DefaultOwnership = DefaultOwnershipKind.None;
                    route.IsBlockedByCurrentDefault = false;
                }
            }
        }

        private static void AnnotateOverlappingRoutes(ScanSnapshot snapshot)
        {
            var byExt = snapshot.Routes.GroupBy(r => r.Extension, StringComparer.OrdinalIgnoreCase);
            foreach (var grp in byExt)
            {
                var list = grp.ToList();
                if (list.Count <= 1) continue;

                foreach (var route in list)
                {
                    foreach (var other in list)
                    {
                        if (string.Equals(route.RouteId, other.RouteId, StringComparison.OrdinalIgnoreCase)) continue;
                        route.OverlappingRouteIds.Add(other.RouteId);
                        if (string.Equals(route.ProductId, other.ProductId, StringComparison.OrdinalIgnoreCase))
                        {
                            route.HasDualRouteInSameProduct = true;
                        }
                        else
                        {
                            route.HasCrossProductOverlap = true;
                        }
                    }
                }
            }
        }
    }
}
