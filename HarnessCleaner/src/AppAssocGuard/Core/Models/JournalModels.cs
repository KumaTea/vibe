using System;
using System.Collections.Generic;

namespace AppAssocGuard.Core.Models
{
    public enum JournalEntryState
    {
        Pending = 0,
        InFlight = 1,
        Committed = 2,
        Failed = 3,
        RolledBack = 4,
        RollbackConflict = 5,
        Skipped = 6
    }

    public enum JournalStatus
    {
        Pending = 0,
        Completed = 1,
        FailedAndRolledBack = 2,
        FailedWithRollbackConflicts = 3,
        RolledBack = 4,
        PartiallyRolledBack = 5,
        AbortedBeforeWrite = 6
    }

    public sealed class RegistryStateImage
    {
        public bool KeyExists { get; set; }
        public bool ValueExists { get; set; }
        public RegistryValueKindEx Kind { get; set; }
        public string RawBytesBase64 { get; set; }

        public byte[] GetRawBytes()
        {
            if (string.IsNullOrEmpty(RawBytesBase64)) return new byte[0];
            return Convert.FromBase64String(RawBytesBase64);
        }

        public static RegistryStateImage FromSnapshot(RegistryValueSnapshot snapshot)
        {
            return new RegistryStateImage
            {
                KeyExists = snapshot.KeyExists,
                ValueExists = snapshot.ValueExists,
                Kind = snapshot.ValueExists ? snapshot.Kind : RegistryValueKindEx.None,
                RawBytesBase64 = snapshot.ValueExists && snapshot.RawBytes != null
                    ? Convert.ToBase64String(snapshot.RawBytes)
                    : null
            };
        }

        public static RegistryStateImage DeletedValuePostimage()
        {
            return new RegistryStateImage
            {
                KeyExists = true,
                ValueExists = false,
                Kind = RegistryValueKindEx.None,
                RawBytesBase64 = null
            };
        }

        public bool MatchesSnapshot(RegistryValueSnapshot live)
        {
            if (live == null) return false;
            if (KeyExists != live.KeyExists || ValueExists != live.ValueExists) return false;
            if (!ValueExists) return true;
            if (Kind != live.Kind) return false;
            return RegistryValueSnapshot.AreBytesEqual(GetRawBytes(), live.RawBytes);
        }
    }

    public sealed class JournalEntry
    {
        public int Sequence { get; set; }
        public string OperationId { get; set; }
        public string RouteId { get; set; }
        public string ProductId { get; set; }
        public string GroupId { get; set; }
        public string Extension { get; set; }
        public string ProgId { get; set; }
        public string Action { get; set; } = "DeleteValue";
        public RegistryHiveKind Hive { get; set; }
        public RegistryViewKind View { get; set; }
        public string SubKeyPath { get; set; }
        public string ValueName { get; set; }
        public RegistryStateImage Preimage { get; set; }
        public RegistryStateImage ExpectedPostimage { get; set; }
        public JournalEntryState State { get; set; }
        public string ErrorMessage { get; set; }
        public string UpdatedUtc { get; set; }
    }

    public sealed class JournalDocument
    {
        public const string CurrentSchemaVersion = "1.0";

        public string SchemaVersion { get; set; } = CurrentSchemaVersion;
        public string JournalId { get; set; }
        public string PlanId { get; set; }
        public string CreatedUtc { get; set; }
        public string ToolVersion { get; set; }
        public string RuleVersion { get; set; }
        public string MachineName { get; set; }
        public string UserSid { get; set; }
        public string OsVersion { get; set; }
        public int OsBuild { get; set; }
        public Dictionary<string, string> ProductVersions { get; set; } = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        public JournalStatus Status { get; set; }
        public List<JournalEntry> Entries { get; set; } = new List<JournalEntry>();
        public string IntegritySha256 { get; set; }
    }

    public sealed class ExecutionResult
    {
        public bool Succeeded { get; set; }
        public bool BlockedByRunningProcess { get; set; }
        public bool AbortedByDrift { get; set; }
        public bool AbortedBySafetyPolicy { get; set; }
        public bool ShellNotified { get; set; }
        public string JournalPath { get; set; }
        public JournalStatus FinalStatus { get; set; }
        public int CommittedCount { get; set; }
        public int FailedCount { get; set; }
        public int RolledBackCount { get; set; }
        public int ConflictCount { get; set; }
        public string SummaryMessage { get; set; }
        public List<string> Details { get; set; } = new List<string>();
    }
}
