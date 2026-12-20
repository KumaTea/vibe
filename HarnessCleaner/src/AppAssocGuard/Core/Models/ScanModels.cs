using System;
using System.Collections.Generic;

namespace AppAssocGuard.Core.Models
{
    public static class ProductIds
    {
        public const string All = "all";
        public const string WorkBuddy = "workbuddy";
        public const string Doubao = "doubao";
    }

    public sealed class RunningProcessInfo
    {
        public string ProcessName { get; set; }
        public int Pid { get; set; }
        public string ExecutablePath { get; set; }
    }

    public enum DefaultOwnershipKind
    {
        None = 0,
        ImplicitSoleFallback = 1,
        ExplicitDefault = 2
    }

    public sealed class EffectiveAssociationInfo
    {
        public string Extension { get; set; }
        public string EffectiveProgId { get; set; }
        public string EffectiveExecutable { get; set; }
        public string FriendlyAppName { get; set; }
        public string UserChoiceProgId { get; set; }
        public string UserChoiceLatestProgId { get; set; }
        public string DirectHkcuDefaultProgId { get; set; }
        public string DirectHklmDefaultProgId { get; set; }
        public bool QuerySucceeded { get; set; }
        public string QueryError { get; set; }
    }

    public enum MarkerMatchStatus
    {
        NotApplicable = 0,
        Matched = 1,
        Mismatch = 2,
        Missing = 3,
        InvalidFormat = 4
    }

    public sealed class WorkBuddyMarkerInfo
    {
        public string SettingsPath { get; set; }
        public string RawMarker { get; set; }
        public MarkerMatchStatus Status { get; set; }
        public int SegmentCount { get; set; }
        public string SchemaPrefix { get; set; }
        public string Platform { get; set; }
        public string MarkerAppVersion { get; set; }
        public string MarkerExecutablePath { get; set; }
        public string MarkerIconRoot { get; set; }
        public string MarkerRegisteredAppName { get; set; }
        public string MarkerScope { get; set; }
        public string MarkerInstallMtime { get; set; }
        public List<string> MarkerExtensions { get; set; } = new List<string>();
        public List<string> MismatchReasons { get; set; } = new List<string>();
        public bool HasRepairRetry { get; set; }
        public bool? MarkdownDefaultClaimAttempted { get; set; }
        public bool HasFallbackClaims { get; set; }
        public string Advice { get; set; }
    }

    public sealed class ProductInstallInfo
    {
        public string ProductId { get; set; }
        public string DisplayName { get; set; }
        public bool IsInstalled { get; set; }
        public string ActiveVersion { get; set; }
        public string InstallRoot { get; set; }
        public string ExecutablePath { get; set; }
        public string IconSourcePath { get; set; }
        public string UserDataDir { get; set; }
        public string DynamicBrowserSuffix { get; set; }
        public long? ExecutableMtimeMs { get; set; }
        public List<string> DetectionNotes { get; set; } = new List<string>();
    }

    public enum AdvertisementSlotKind
    {
        OpenWithProgids = 0,
        SupportedTypes = 1,
        CapabilitiesFileAssociations = 2
    }

    public sealed class PhysicalAdvertisement
    {
        public AdvertisementSlotKind SlotKind { get; set; }
        public RegistryValueSnapshot Snapshot { get; set; }
        public bool SharedAcrossViews { get; set; }
    }

    public sealed class AssociationRoute
    {
        public string RouteId { get; set; }
        public string ProductId { get; set; }
        public string ProductDisplayName { get; set; }
        public string GroupId { get; set; }
        public string GroupDisplayName { get; set; }
        public bool PreselectedByDefault { get; set; }
        public string Extension { get; set; }
        public string ProgId { get; set; }
        public string CapabilitiesRoot { get; set; }
        public string CommandLine { get; set; }
        public string ResolvedExecutable { get; set; }
        public bool OwnershipVerified { get; set; }
        public string OwnershipReason { get; set; }
        public DefaultOwnershipKind DefaultOwnership { get; set; }
        public bool IsBlockedByCurrentDefault { get; set; }
        public string BlockReason { get; set; }
        public EffectiveAssociationInfo EffectiveAssociation { get; set; }
        public bool HasDualRouteInSameProduct { get; set; }
        public bool HasCrossProductOverlap { get; set; }
        public List<string> OverlappingRouteIds { get; set; } = new List<string>();
        public string RetriggerNote { get; set; }
        public List<PhysicalAdvertisement> Advertisements { get; set; } = new List<PhysicalAdvertisement>();
    }

    public sealed class DiagnosticFinding
    {
        public string Category { get; set; } // HKLM, ContextMenu, ShareTarget, Legacy, UpdateStatus, ProtectedAnchor, ShellExt, RemoteState
        public string ProductId { get; set; }
        public string Severity { get; set; } // Info, Warning, Protected
        public string Title { get; set; }
        public string Location { get; set; }
        public string Detail { get; set; }
    }

    public sealed class ScanSnapshot
    {
        public const string CurrentRuleVersion = "2026.12.20-v1";
        public const string CurrentToolVersion = "1.0.0";

        public DateTime ScannedAtUtc { get; set; }
        public string MachineName { get; set; }
        public string UserSid { get; set; }
        public string OsVersion { get; set; }
        public int OsBuild { get; set; }
        public string RuleVersion { get; set; } = CurrentRuleVersion;
        public string ToolVersion { get; set; } = CurrentToolVersion;

        public Dictionary<string, ProductInstallInfo> Products { get; set; } = new Dictionary<string, ProductInstallInfo>(StringComparer.OrdinalIgnoreCase);
        public WorkBuddyMarkerInfo WorkBuddyMarker { get; set; }
        public List<RunningProcessInfo> RunningTargetProcesses { get; set; } = new List<RunningProcessInfo>();
        public List<AssociationRoute> Routes { get; set; } = new List<AssociationRoute>();
        public List<DiagnosticFinding> Findings { get; set; } = new List<DiagnosticFinding>();
        public List<string> Warnings { get; set; } = new List<string>();
    }

    public sealed class PlannedOperation
    {
        public int Sequence { get; set; }
        public string OperationId { get; set; }
        public string RouteId { get; set; }
        public string ProductId { get; set; }
        public string GroupId { get; set; }
        public string Extension { get; set; }
        public string ProgId { get; set; }
        public AdvertisementSlotKind SlotKind { get; set; }
        public RegistryValueSnapshot Preimage { get; set; }
        public string Rationale { get; set; }
    }

    public sealed class ResidualRouteNotice
    {
        public string Extension { get; set; }
        public string RemainingRouteId { get; set; }
        public string RemainingProductId { get; set; }
        public string RemainingGroupDisplayName { get; set; }
        public string RemainingProgId { get; set; }
        public string Message { get; set; }
    }

    public sealed class SkippedRouteNotice
    {
        public string RouteId { get; set; }
        public string Extension { get; set; }
        public string ProgId { get; set; }
        public string Reason { get; set; }
    }

    public sealed class CleanupPlan
    {
        public string PlanId { get; set; }
        public DateTime CreatedAtUtc { get; set; }
        public string UserSid { get; set; }
        public string MachineName { get; set; }
        public string RuleVersion { get; set; }
        public string ToolVersion { get; set; }
        public string WorkBuddyRawMarkerAtScan { get; set; }
        public Dictionary<string, string> ProductVersions { get; set; } = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        public List<PlannedOperation> Operations { get; set; } = new List<PlannedOperation>();
        public List<ResidualRouteNotice> ResidualRoutes { get; set; } = new List<ResidualRouteNotice>();
        public List<SkippedRouteNotice> SkippedRoutes { get; set; } = new List<SkippedRouteNotice>();
    }
}
