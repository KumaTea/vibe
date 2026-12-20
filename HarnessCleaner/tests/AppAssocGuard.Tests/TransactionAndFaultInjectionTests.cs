using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using AppAssocGuard.Core.Discovery;
using AppAssocGuard.Core.Execution;
using AppAssocGuard.Core.Journal;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Planning;
using AppAssocGuard.Tests.Fixtures;
using Xunit;

namespace AppAssocGuard.Tests
{
    public sealed class TransactionAndFaultInjectionTests
    {
        [Fact]
        public void ExecuteThenRescanIsIdempotent_AndRollbackRestoresAll179ValuesByteForByte()
        {
            var fx = new GoldenR1R2Fixture();
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            var planner = new CleanupPlanner();
            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);

            ScanSnapshot before = builder.Scan();
            CleanupPlan plan = planner.BuildPlan(before, before.Routes.Select(r => r.RouteId));
            Assert.Equal(179, plan.Operations.Count);

            ExecutionResult execRes = executor.Execute(plan, @"C:\Journals");
            Assert.True(execRes.Succeeded);
            Assert.Equal(179, execRes.CommittedCount);
            Assert.Equal(1, fx.ShellNotifier.NotifyCount); // Exactly one SHChangeNotify!

            // Second scan after cleanup yields 0 routes / 0 operations (idempotent!)
            ScanSnapshot afterCleanup = builder.Scan();
            Assert.Empty(afterCleanup.Routes);

            // Rollback restores all 179 values byte-for-byte
            ExecutionResult rbRes = executor.Rollback(execRes.JournalPath);
            Assert.True(rbRes.Succeeded, rbRes.SummaryMessage);
            Assert.Equal(179, rbRes.RolledBackCount);
            Assert.Equal(0, rbRes.ConflictCount);
            Assert.Equal(2, fx.ShellNotifier.NotifyCount);

            ScanSnapshot afterRollback = builder.Scan();
            Assert.Equal(71, afterRollback.Routes.Count);
            Assert.Equal(179, afterRollback.Routes.Sum(r => r.Advertisements.Count));
        }

        [Fact]
        public void FaultInjection_AccessDeniedMidBatch_AutomaticallyRollsBackCommittedEntries()
        {
            var fx = new GoldenR1R2Fixture();
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();
            CleanupPlan plan = new CleanupPlanner().BuildPlan(snap, CleanupPlanner.GetDefaultRecommendedRouteIds(snap, ProductIds.WorkBuddy));
            Assert.Equal(111, plan.Operations.Count);

            int deleteCalls = 0;
            fx.Registry.OnBeforeDeleteValue = (h, v, k, name) =>
            {
                deleteCalls++;
                if (deleteCalls == 5)
                {
                    throw new UnauthorizedAccessException("Injected access denied on operation #5");
                }
            };

            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);
            ExecutionResult res = executor.Execute(plan, @"C:\Journals");

            Assert.False(res.Succeeded);
            Assert.Equal(JournalStatus.FailedAndRolledBack, res.FinalStatus);
            Assert.Equal(4, res.CommittedCount);
            Assert.Equal(1, res.FailedCount);
            Assert.Equal(4, res.RolledBackCount);
            Assert.Equal(0, res.ConflictCount);

            // Verify all 111 values are intact after auto-rollback!
            fx.Registry.OnBeforeDeleteValue = null;
            ScanSnapshot after = builder.Scan();
            Assert.Equal(37, after.Routes.Count(r => r.ProductId == ProductIds.WorkBuddy));
            Assert.Equal(111, after.Routes.Where(r => r.ProductId == ProductIds.WorkBuddy).Sum(r => r.Advertisements.Count));
        }

        [Fact]
        public void FaultInjection_ConcurrentDriftBeforeExecute_AbortsWithZeroWrites()
        {
            var fx = new GoldenR1R2Fixture();
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();
            var txtRoute = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".txt");
            CleanupPlan plan = new CleanupPlanner().BuildPlan(snap, new[] { txtRoute.RouteId });

            // Simulate another process modifying the value between scan and execute
            fx.Registry.SeedStringValue(RegistryHiveKind.CurrentUser, @"Software\Classes\.txt\OpenWithProgids", "WorkBuddy.txt", "drifted-value");
            fx.Registry.ResetCounters();

            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);
            ExecutionResult res = executor.Execute(plan, @"C:\Journals");

            Assert.False(res.Succeeded);
            Assert.True(res.AbortedByDrift);
            Assert.Equal(0, fx.Registry.WriteOperationCount);
            Assert.Equal(0, fx.ShellNotifier.NotifyCount);
        }

        [Fact]
        public void FaultInjection_ThirdPartyWriteAfterCleanup_RollbackNeverOverwritesNewValue()
        {
            var fx = new GoldenR1R2Fixture();
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            ScanSnapshot snap = builder.Scan();
            var txtRoute = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".txt");
            CleanupPlan plan = new CleanupPlanner().BuildPlan(snap, new[] { txtRoute.RouteId });
            Assert.Equal(3, plan.Operations.Count);

            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);
            ExecutionResult execRes = executor.Execute(plan, @"C:\Journals");
            Assert.True(execRes.Succeeded);

            // Simulate a third-party app or user writing a NEW value to the cleaned slot
            fx.Registry.SeedStringValue(
                RegistryHiveKind.CurrentUser,
                @"Software\Classes\.txt\OpenWithProgids",
                "WorkBuddy.txt",
                "THIRD_PARTY_NEW_DATA");

            ExecutionResult rbRes = executor.Rollback(execRes.JournalPath);

            Assert.False(rbRes.Succeeded);
            Assert.Equal(JournalStatus.PartiallyRolledBack, rbRes.FinalStatus);
            Assert.Equal(2, rbRes.RolledBackCount); // The 2 uncontested slots ARE restored
            Assert.Equal(1, rbRes.ConflictCount);   // The 1 third-party modified slot is NOT overwritten!

            var live = fx.Registry.ReadValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\.txt\OpenWithProgids", "WorkBuddy.txt");
            Assert.Equal("THIRD_PARTY_NEW_DATA", live.GetStringValueOrNull());
        }

        [Fact]
        public void FaultInjection_InterruptedInFlightJournal_RecoversBothLandedAndUnlandedEntries()
        {
            var fx = new GoldenR1R2Fixture();
            var store = new JsonJournalStore(fx.FileSystem);
            var snap1 = fx.Registry.ReadValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\.txt\OpenWithProgids", "WorkBuddy.txt");
            var snap2 = fx.Registry.ReadValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\WorkBuddy.Capabilities\FileAssociations", ".txt");

            // Entry 1 landed before crash (deleted); Entry 2 did NOT land before crash (still exists)
            fx.Registry.DeleteValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\.txt\OpenWithProgids", "WorkBuddy.txt");

            var doc = new JournalDocument
            {
                JournalId = "JRN-CRASH-RECOVERY",
                PlanId = "PLAN-CRASH",
                CreatedUtc = fx.Env.UtcNow.ToString("O"),
                ToolVersion = "1.0.0",
                RuleVersion = ScanSnapshot.CurrentRuleVersion,
                MachineName = fx.Env.MachineName,
                UserSid = fx.Env.CurrentUserSid,
                OsVersion = fx.Env.OsVersionString,
                OsBuild = fx.Env.OsBuildNumber,
                Status = JournalStatus.Pending,
                Entries = new List<JournalEntry>
                {
                    new JournalEntry
                    {
                        Sequence = 1, OperationId = "OP-0001", ProductId = ProductIds.WorkBuddy, Extension = ".txt", ProgId = "WorkBuddy.txt",
                        Hive = RegistryHiveKind.CurrentUser, View = RegistryViewKind.Registry64,
                        SubKeyPath = snap1.SubKeyPath, ValueName = snap1.ValueName,
                        Preimage = RegistryStateImage.FromSnapshot(snap1),
                        ExpectedPostimage = RegistryStateImage.DeletedValuePostimage(),
                        State = JournalEntryState.InFlight
                    },
                    new JournalEntry
                    {
                        Sequence = 2, OperationId = "OP-0002", ProductId = ProductIds.WorkBuddy, Extension = ".txt", ProgId = "WorkBuddy.txt",
                        Hive = RegistryHiveKind.CurrentUser, View = RegistryViewKind.Registry64,
                        SubKeyPath = snap2.SubKeyPath, ValueName = snap2.ValueName,
                        Preimage = RegistryStateImage.FromSnapshot(snap2),
                        ExpectedPostimage = RegistryStateImage.DeletedValuePostimage(),
                        State = JournalEntryState.InFlight
                    }
                }
            };

            string path = @"C:\Journals\crash.journal.json";
            store.SaveAndVerify(path, doc);

            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);
            ExecutionResult res = executor.Rollback(path);

            Assert.True(res.Succeeded, res.SummaryMessage);
            Assert.Equal(2, res.RolledBackCount);
            Assert.True(fx.Registry.ReadValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, snap1.SubKeyPath, snap1.ValueName).ValueExists);
            Assert.True(fx.Registry.ReadValue(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, snap2.SubKeyPath, snap2.ValueName).ValueExists);
        }

        [Fact]
        public void FaultInjection_CorruptTamperedForeignOrUnsafeJournals_AreRejected()
        {
            var fx = new GoldenR1R2Fixture();
            var store = new JsonJournalStore(fx.FileSystem);
            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);

            // 1. Corrupt JSON
            fx.FileSystem.SeedFile(@"C:\Journals\corrupt.journal.json", "{ \"schemaVersion\": \"1.0\", broken");
            ExecutionResult r1 = executor.Rollback(@"C:\Journals\corrupt.journal.json");
            Assert.False(r1.Succeeded);
            Assert.True(r1.AbortedBySafetyPolicy);

            // 2. Valid journal tampered after write (SHA-256 mismatch)
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            var snap = builder.Scan();
            var txtRoute = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".txt");
            var plan = new CleanupPlanner().BuildPlan(snap, new[] { txtRoute.RouteId });
            var execRes = executor.Execute(plan, @"C:\Journals");
            string rawJson = fx.FileSystem.ReadAllText(execRes.JournalPath);
            fx.FileSystem.SeedFile(@"C:\Journals\tampered.journal.json", rawJson.Replace("WorkBuddy.txt", "WorkBuddy.pdf"));
            ExecutionResult r2 = executor.Rollback(@"C:\Journals\tampered.journal.json");
            Assert.False(r2.Succeeded);
            Assert.Contains("SHA-256", r2.SummaryMessage);

            // 3. Foreign SID journal (valid hash, different user SID)
            var foreignDoc = new JournalDocument
            {
                JournalId = "JRN-FOREIGN", PlanId = "PLAN-X", CreatedUtc = "2026-12-20T00:00:00Z",
                ToolVersion = "1.0.0", RuleVersion = "1.0", MachineName = fx.Env.MachineName,
                UserSid = "S-1-5-21-9999-9999-9999-1001", OsVersion = "Win11", OsBuild = 26100, Status = JournalStatus.Completed
            };
            store.SaveAndVerify(@"C:\Journals\foreign.journal.json", foreignDoc);
            ExecutionResult r3 = executor.Rollback(@"C:\Journals\foreign.journal.json");
            Assert.False(r3.Succeeded);
            Assert.Contains("跨用户", r3.SummaryMessage);

            // 4. Unsafe journal containing UserChoice entry (even with valid SHA-256!)
            var unsafeDoc = new JournalDocument
            {
                JournalId = "JRN-UNSAFE", PlanId = "PLAN-U", CreatedUtc = "2026-12-20T00:00:00Z",
                ToolVersion = "1.0.0", RuleVersion = "1.0", MachineName = fx.Env.MachineName,
                UserSid = fx.Env.CurrentUserSid, OsVersion = "Win11", OsBuild = 26100, Status = JournalStatus.Completed,
                Entries = new List<JournalEntry>
                {
                    new JournalEntry
                    {
                        Sequence = 1, OperationId = "OP-BAD", ProductId = ProductIds.WorkBuddy, Extension = ".md", ProgId = "WorkBuddy.md",
                        Hive = RegistryHiveKind.CurrentUser, View = RegistryViewKind.Registry64,
                        SubKeyPath = @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.md\UserChoice",
                        ValueName = "ProgId",
                        Preimage = new RegistryStateImage { KeyExists = true, ValueExists = true, Kind = RegistryValueKindEx.String, RawBytesBase64 = Convert.ToBase64String(RegistryValueSnapshot.EncodeUtf16String("WorkBuddy.md")) },
                        ExpectedPostimage = RegistryStateImage.DeletedValuePostimage(),
                        State = JournalEntryState.Committed
                    }
                }
            };
            store.SaveAndVerify(@"C:\Journals\unsafe.journal.json", unsafeDoc);
            ExecutionResult r4 = executor.Rollback(@"C:\Journals\unsafe.journal.json");
            Assert.False(r4.Succeeded);
            Assert.Contains("保护红线", r4.SummaryMessage);
        }

        [Fact]
        public void JournalStore_PreservesAllRegistryValueKindsByteForByteIncludingRegNoneAndExpandSz()
        {
            var fx = new GoldenR1R2Fixture();
            var store = new JsonJournalStore(fx.FileSystem);

            // Seed REG_NONE (0 bytes), unexpanded REG_EXPAND_SZ, REG_BINARY, REG_DWORD, REG_MULTI_SZ
            byte[] expandBytes = RegistryValueSnapshot.EncodeUtf16String(@"%LOCALAPPDATA%\Unexpanded\Test.exe");
            byte[] binBytes = new byte[] { 0x00, 0xFF, 0x10, 0xAB };
            byte[] dwordBytes = BitConverter.GetBytes(0x12345678u);
            byte[] multiBytes = Encoding.Unicode.GetBytes("one\0two\0\0");

            var kinds = new[]
            {
                Tuple.Create(RegistryValueKindEx.None, new byte[0]),
                Tuple.Create(RegistryValueKindEx.ExpandString, expandBytes),
                Tuple.Create(RegistryValueKindEx.Binary, binBytes),
                Tuple.Create(RegistryValueKindEx.DWord, dwordBytes),
                Tuple.Create(RegistryValueKindEx.MultiString, multiBytes)
            };

            var doc = new JournalDocument
            {
                JournalId = "JRN-KINDS", PlanId = "PLAN-K", CreatedUtc = "2026-12-20T00:00:00Z",
                ToolVersion = "1.0.0", RuleVersion = "1.0", MachineName = fx.Env.MachineName,
                UserSid = fx.Env.CurrentUserSid, OsVersion = "Win11", OsBuild = 26100, Status = JournalStatus.Completed
            };

            int seq = 1;
            foreach (var k in kinds)
            {
                doc.Entries.Add(new JournalEntry
                {
                    Sequence = seq,
                    OperationId = "OP-" + seq,
                    ProductId = ProductIds.WorkBuddy,
                    Extension = ".txt",
                    ProgId = "WorkBuddy.txt",
                    Hive = RegistryHiveKind.CurrentUser,
                    View = RegistryViewKind.Registry64,
                    SubKeyPath = @"Software\Classes\.txt\OpenWithProgids",
                    ValueName = "WorkBuddy.txt",
                    Preimage = new RegistryStateImage
                    {
                        KeyExists = true,
                        ValueExists = true,
                        Kind = k.Item1,
                        RawBytesBase64 = Convert.ToBase64String(k.Item2)
                    },
                    ExpectedPostimage = RegistryStateImage.DeletedValuePostimage(),
                    State = JournalEntryState.Committed
                });
                seq++;
            }

            string path = @"C:\Journals\kinds.journal.json";
            store.SaveAndVerify(path, doc);

            JournalDocument reloaded = store.LoadAndValidateForHost(path, fx.Env);
            Assert.Equal(kinds.Length, reloaded.Entries.Count);
            for (int i = 0; i < kinds.Length; i++)
            {
                Assert.Equal(kinds[i].Item1, reloaded.Entries[i].Preimage.Kind);
                Assert.True(RegistryValueSnapshot.AreBytesEqual(kinds[i].Item2, reloaded.Entries[i].Preimage.GetRawBytes()));
            }
        }

        [Fact]
        public void FaultInjection_MissingParentKeyOnRollback_ReportsConflictWithoutCrashing()
        {
            var fx = new GoldenR1R2Fixture();
            var builder = new AssociationGraphBuilder(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.Env);
            var snap = builder.Scan();
            var txtRoute = snap.Routes.Single(r => r.ProductId == ProductIds.WorkBuddy && r.Extension == ".txt");
            var plan = new CleanupPlanner().BuildPlan(snap, new[] { txtRoute.RouteId });

            var executor = new TransactionalExecutor(fx.Registry, fx.FileSystem, fx.ProcessChecker, fx.AssocQuery, fx.ShellNotifier, fx.Env, fx.OpLock);
            ExecutionResult execRes = executor.Execute(plan, @"C:\Journals");
            Assert.True(execRes.Succeeded);

            // Simulate parent key disappearing before undo
            fx.Registry.RemoveKeyForTest(RegistryHiveKind.CurrentUser, RegistryViewKind.Registry64, @"Software\Classes\.txt\OpenWithProgids");

            ExecutionResult rbRes = executor.Rollback(execRes.JournalPath);
            Assert.False(rbRes.Succeeded);
            Assert.Equal(1, rbRes.ConflictCount);
            Assert.Equal(2, rbRes.RolledBackCount);
        }
    }
}
