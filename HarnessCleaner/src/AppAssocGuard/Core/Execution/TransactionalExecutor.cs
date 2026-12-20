using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Discovery;
using AppAssocGuard.Core.Journal;
using AppAssocGuard.Core.Json;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Rules;

namespace AppAssocGuard.Core.Execution
{
    public sealed class TransactionalExecutor
    {
        private readonly IRegistryStore _registry;
        private readonly IFileSystem _fs;
        private readonly IProcessChecker _processChecker;
        private readonly IAssociationQuery _assocQuery;
        private readonly IShellNotifier _shellNotifier;
        private readonly IEnvironmentContext _env;
        private readonly IOperationLock _opLock;
        private readonly JsonJournalStore _journalStore;
        private readonly IReadOnlyList<IProductAdapter> _adapters;

        public TransactionalExecutor(
            IRegistryStore registry,
            IFileSystem fs,
            IProcessChecker processChecker,
            IAssociationQuery assocQuery,
            IShellNotifier shellNotifier,
            IEnvironmentContext env,
            IOperationLock opLock,
            IEnumerable<IProductAdapter> adapters = null)
        {
            _registry = registry ?? throw new ArgumentNullException(nameof(registry));
            _fs = fs ?? throw new ArgumentNullException(nameof(fs));
            _processChecker = processChecker ?? throw new ArgumentNullException(nameof(processChecker));
            _assocQuery = assocQuery ?? throw new ArgumentNullException(nameof(assocQuery));
            _shellNotifier = shellNotifier ?? throw new ArgumentNullException(nameof(shellNotifier));
            _env = env ?? throw new ArgumentNullException(nameof(env));
            _opLock = opLock ?? throw new ArgumentNullException(nameof(opLock));
            _journalStore = new JsonJournalStore(_fs);
            _adapters = adapters != null
                ? adapters.ToList()
                : new List<IProductAdapter> { new WorkBuddyAdapter(), new DoubaoAdapter() };
        }

        public ExecutionResult Execute(
            CleanupPlan plan,
            string journalDirectory,
            bool allowRunningProcessOverride = false)
        {
            var result = new ExecutionResult();
            if (plan == null || plan.Operations.Count == 0)
            {
                result.Succeeded = true;
                result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                result.SummaryMessage = "清理计划为空，未执行任何写入。";
                return result;
            }

            string lockName = "Local\\AppAssocGuard_WriteLock_" + (_env.CurrentUserSid ?? "default");
            using (_opLock.Acquire(lockName, TimeSpan.FromSeconds(5)))
            {
                // 1. Verify SID binding
                if (!string.Equals(plan.UserSid, _env.CurrentUserSid, StringComparison.OrdinalIgnoreCase))
                {
                    result.AbortedBySafetyPolicy = true;
                    result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                    result.SummaryMessage = "当前用户 SID 与计划不匹配，已中止执行。";
                    return result;
                }

                // 2. Check running target processes (never kill!)
                var affectedProductIds = new HashSet<string>(
                    plan.Operations.Select(o => o.ProductId), StringComparer.OrdinalIgnoreCase);

                var targetProcNames = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var adapter in _adapters)
                {
                    if (affectedProductIds.Contains(adapter.ProductId))
                    {
                        foreach (string pn in adapter.TargetProcessNames) targetProcNames.Add(pn);
                    }
                }

                var running = _processChecker.GetRunningProcesses(targetProcNames);
                if (running != null && running.Count > 0 && !allowRunningProcessOverride)
                {
                    result.BlockedByRunningProcess = true;
                    result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                    result.SummaryMessage = "检测到目标软件正在运行：" +
                        string.Join(", ", running.Select(p => p.ProcessName + " (PID " + p.Pid + ")")) +
                        "。请先完全退出对应软件后再执行清理（本工具绝不强杀进程）。";
                    return result;
                }

                // 3. Re-validate every operation against hardcoded ProtectedPathDenylist
                foreach (var op in plan.Operations)
                {
                    var safety = ProtectedPathDenylist.ValidateValueMutation(
                        op.Preimage.Hive, op.Preimage.SubKeyPath, op.Preimage.ValueName);
                    if (!safety.IsAllowed)
                    {
                        result.AbortedBySafetyPolicy = true;
                        result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                        result.SummaryMessage = "安全策略拦截操作 " + op.OperationId + ": " + safety.DenialReason;
                        return result;
                    }
                }

                // 4. Preflight drift check: WorkBuddy marker, effective defaults, exact preimage bytes
                if (affectedProductIds.Contains(ProductIds.WorkBuddy))
                {
                    string currentMarker = ReadCurrentWorkBuddyRawMarker();
                    if (!string.Equals(currentMarker ?? string.Empty, plan.WorkBuddyRawMarkerAtScan ?? string.Empty, StringComparison.Ordinal))
                    {
                        result.AbortedByDrift = true;
                        result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                        result.SummaryMessage = "检测到 WorkBuddy officeFileAssociationsRepairMarker 在扫描后发生变化，已中止写入，请重新扫描。";
                        return result;
                    }
                }

                // Re-check effective default handlers for all affected extensions
                var affectedExtensions = plan.Operations
                    .Select(o => new { o.Extension, o.ProductId })
                    .Distinct()
                    .ToList();
                foreach (var item in affectedExtensions)
                {
                    if (IsCurrentlyDefaultForProduct(item.Extension, item.ProductId, out string evidence))
                    {
                        result.AbortedByDrift = true;
                        result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                        result.SummaryMessage = "写前复核发现 " + item.Extension + " 当前默认程序已变为目标软件（" + evidence + "），已中止写入，请重新扫描。";
                        return result;
                    }
                }

                // Re-check exact preimage bytes for all operations before touching anything
                foreach (var op in plan.Operations)
                {
                    var live = _registry.ReadValue(op.Preimage.Hive, op.Preimage.View, op.Preimage.SubKeyPath, op.Preimage.ValueName);
                    if (live == null || live.AccessDenied || !op.Preimage.ByteEquals(live))
                    {
                        result.AbortedByDrift = true;
                        result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                        result.SummaryMessage = "写前并发漂移校验失败：" + op.Preimage.SubKeyPath + "\\" + op.Preimage.ValueName +
                                                " 与扫描快照不一致或拒绝访问，未执行任何写入，请重新扫描。";
                        return result;
                    }
                }

                // 5. Build and durably persist Journal BEFORE any registry mutation
                string targetDir = string.IsNullOrWhiteSpace(journalDirectory)
                    ? _journalStore.GetDefaultJournalDirectory(_env)
                    : journalDirectory;
                string journalId = "JRN-" + _env.UtcNow.ToString("yyyyMMdd-HHmmss") + "-" +
                                   plan.PlanId.Replace("PLAN-", string.Empty).Substring(0, Math.Min(8, plan.PlanId.Length));
                string journalPath = _journalStore.BuildJournalFilePath(targetDir, journalId);

                var doc = new JournalDocument
                {
                    JournalId = journalId,
                    PlanId = plan.PlanId,
                    CreatedUtc = _env.UtcNow.ToString("O"),
                    ToolVersion = plan.ToolVersion,
                    RuleVersion = plan.RuleVersion,
                    MachineName = _env.MachineName,
                    UserSid = _env.CurrentUserSid,
                    OsVersion = _env.OsVersionString,
                    OsBuild = _env.OsBuildNumber,
                    ProductVersions = new Dictionary<string, string>(plan.ProductVersions, StringComparer.OrdinalIgnoreCase),
                    Status = JournalStatus.Pending
                };

                foreach (var op in plan.Operations)
                {
                    doc.Entries.Add(new JournalEntry
                    {
                        Sequence = op.Sequence,
                        OperationId = op.OperationId,
                        RouteId = op.RouteId,
                        ProductId = op.ProductId,
                        GroupId = op.GroupId,
                        Extension = op.Extension,
                        ProgId = op.ProgId,
                        Action = "DeleteValue",
                        Hive = op.Preimage.Hive,
                        View = op.Preimage.View,
                        SubKeyPath = op.Preimage.SubKeyPath,
                        ValueName = op.Preimage.ValueName,
                        Preimage = RegistryStateImage.FromSnapshot(op.Preimage),
                        ExpectedPostimage = RegistryStateImage.DeletedValuePostimage(),
                        State = JournalEntryState.Pending,
                        UpdatedUtc = _env.UtcNow.ToString("O")
                    });
                }

                try
                {
                    _journalStore.SaveAndVerify(journalPath, doc);
                    result.JournalPath = journalPath;
                }
                catch (Exception ex)
                {
                    result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                    result.SummaryMessage = "事务日志写入或回读校验失败，已中止且未做任何注册表修改: " + ex.Message;
                    return result;
                }

                // 6. Execute entries one-by-one with immediate pre-write byte check and post-write read-back
                bool anyMutationOccurred = false;
                bool failed = false;
                string failureReason = null;

                foreach (JournalEntry entry in doc.Entries)
                {
                    // Immediate re-check right before mutating this entry (minimizes race window)
                    var liveBefore = _registry.ReadValue(entry.Hive, entry.View, entry.SubKeyPath, entry.ValueName);
                    if (liveBefore == null || liveBefore.AccessDenied || !entry.Preimage.MatchesSnapshot(liveBefore))
                    {
                        entry.State = JournalEntryState.Failed;
                        entry.ErrorMessage = "执行中途检测到并发漂移或拒绝访问。";
                        entry.UpdatedUtc = _env.UtcNow.ToString("O");
                        failed = true;
                        failureReason = entry.OperationId + ": " + entry.ErrorMessage;
                        result.AbortedByDrift = true;
                        result.FailedCount++;
                        _journalStore.SaveAndVerify(journalPath, doc);
                        break;
                    }

                    entry.State = JournalEntryState.InFlight;
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    _journalStore.SaveAndVerify(journalPath, doc);

                    try
                    {
                        _registry.DeleteValue(entry.Hive, entry.View, entry.SubKeyPath, entry.ValueName);
                        anyMutationOccurred = true;

                        var liveAfter = _registry.ReadValue(entry.Hive, entry.View, entry.SubKeyPath, entry.ValueName);
                        if (liveAfter == null || !entry.ExpectedPostimage.MatchesSnapshot(liveAfter))
                        {
                            throw new IOException("删除后回读校验未达到预期缺失状态。");
                        }

                        entry.State = JournalEntryState.Committed;
                        entry.UpdatedUtc = _env.UtcNow.ToString("O");
                        result.CommittedCount++;
                        _journalStore.SaveAndVerify(journalPath, doc);
                    }
                    catch (Exception ex)
                    {
                        entry.State = JournalEntryState.Failed;
                        entry.ErrorMessage = ex.Message;
                        entry.UpdatedUtc = _env.UtcNow.ToString("O");
                        failed = true;
                        failureReason = entry.OperationId + " (" + entry.SubKeyPath + "\\" + entry.ValueName + "): " + ex.Message;
                        result.FailedCount++;
                        TrySaveJournalQuietly(journalPath, doc);
                        break;
                    }
                }

                if (!failed)
                {
                    doc.Status = JournalStatus.Completed;
                    _journalStore.SaveAndVerify(journalPath, doc);

                    if (anyMutationOccurred)
                    {
                        _shellNotifier.NotifyAssociationsChanged();
                        result.ShellNotified = true;
                    }

                    result.Succeeded = true;
                    result.FinalStatus = JournalStatus.Completed;
                    result.SummaryMessage = "安全清理完成：共提交 " + result.CommittedCount + " 项注册表值删除，已记录可验证事务日志并通知 Shell 刷新。";
                    return result;
                }

                // 7. Automatic safe rollback of previously committed entries on mid-batch failure
                int rolledBack = 0;
                int conflicts = 0;
                bool rollbackWrote = PerformSafeRollbackCore(doc, result.Details, ref rolledBack, ref conflicts);

                doc.Status = conflicts == 0
                    ? JournalStatus.FailedAndRolledBack
                    : JournalStatus.FailedWithRollbackConflicts;
                TrySaveJournalQuietly(journalPath, doc);

                if (anyMutationOccurred || rollbackWrote)
                {
                    _shellNotifier.NotifyAssociationsChanged();
                    result.ShellNotified = true;
                }

                result.Succeeded = false;
                result.RolledBackCount = rolledBack;
                result.ConflictCount = conflicts;
                result.FinalStatus = doc.Status;
                result.SummaryMessage = "执行中途失败（" + failureReason + "）。已自动安全回滚 " + rolledBack +
                                        " 项" + (conflicts > 0 ? "，存在 " + conflicts + " 项冲突未覆盖。" : "，注册表已恢复至写前状态。");
                return result;
            }
        }

        public ExecutionResult Rollback(string journalPath)
        {
            var result = new ExecutionResult { JournalPath = journalPath };

            JournalDocument doc;
            try
            {
                doc = _journalStore.LoadAndValidateForHost(journalPath, _env);
            }
            catch (Exception ex)
            {
                result.AbortedBySafetyPolicy = true;
                result.FinalStatus = JournalStatus.AbortedBeforeWrite;
                result.SummaryMessage = "拒绝回滚：" + ex.Message;
                return result;
            }

            string lockName = "Local\\AppAssocGuard_WriteLock_" + (_env.CurrentUserSid ?? "default");
            using (_opLock.Acquire(lockName, TimeSpan.FromSeconds(5)))
            {
                int rolledBack = 0;
                int conflicts = 0;
                bool anyWrite = PerformSafeRollbackCore(doc, result.Details, ref rolledBack, ref conflicts);

                doc.Status = conflicts == 0 ? JournalStatus.RolledBack : JournalStatus.PartiallyRolledBack;
                _journalStore.SaveAndVerify(journalPath, doc);

                if (anyWrite)
                {
                    _shellNotifier.NotifyAssociationsChanged();
                    result.ShellNotified = true;
                }

                result.Succeeded = conflicts == 0;
                result.RolledBackCount = rolledBack;
                result.ConflictCount = conflicts;
                result.FinalStatus = doc.Status;
                result.SummaryMessage = conflicts == 0
                    ? "安全回滚完成：共恢复 " + rolledBack + " 项原始注册表值。"
                    : "部分回滚完成：已恢复 " + rolledBack + " 项，跳过 " + conflicts + " 项已被第三方或用户改动的值（绝不覆盖新值）。";
                return result;
            }
        }

        private bool PerformSafeRollbackCore(
            JournalDocument doc,
            List<string> details,
            ref int rolledBackCount,
            ref int conflictCount)
        {
            bool anyWrite = false;

            // Reverse order of sequence
            var candidates = doc.Entries
                .Where(e => e.State == JournalEntryState.Committed || e.State == JournalEntryState.InFlight)
                .OrderByDescending(e => e.Sequence)
                .ToList();

            foreach (JournalEntry entry in candidates)
            {
                var safety = ProtectedPathDenylist.ValidateValueMutation(entry.Hive, entry.SubKeyPath, entry.ValueName);
                if (!safety.IsAllowed)
                {
                    entry.State = JournalEntryState.RollbackConflict;
                    entry.ErrorMessage = "保护红线阻止回滚: " + safety.DenialReason;
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    conflictCount++;
                    details.Add("[冲突] " + entry.OperationId + ": " + entry.ErrorMessage);
                    continue;
                }

                var live = _registry.ReadValue(entry.Hive, entry.View, entry.SubKeyPath, entry.ValueName);
                if (live == null || live.AccessDenied)
                {
                    entry.State = JournalEntryState.RollbackConflict;
                    entry.ErrorMessage = "回滚读取失败或权限被拒绝。";
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    conflictCount++;
                    details.Add("[冲突] " + entry.OperationId + ": " + entry.ErrorMessage);
                    continue;
                }

                // Already equal to preimage? (e.g., interrupted InFlight before write landed, or idempotent retry)
                if (entry.Preimage.MatchesSnapshot(live))
                {
                    entry.State = JournalEntryState.RolledBack;
                    entry.ErrorMessage = null;
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    rolledBackCount++;
                    details.Add("[已一致] " + entry.OperationId + " 当前已等于原始前镜像，无需写入。");
                    continue;
                }

                // Parent key disappeared? Do not blindly recreate deleted trees
                if (!live.KeyExists)
                {
                    entry.State = JournalEntryState.RollbackConflict;
                    entry.ErrorMessage = "父键已不存在，为防破坏当前结构已跳过恢复。";
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    conflictCount++;
                    details.Add("[冲突] " + entry.OperationId + ": " + entry.ErrorMessage);
                    continue;
                }

                // CRITICAL SAFETY RULE: Only restore if current live state STILL equals ExpectedPostimage!
                // If user or third-party app wrote a new value after cleanup, NEVER overwrite it!
                if (!entry.ExpectedPostimage.MatchesSnapshot(live))
                {
                    entry.State = JournalEntryState.RollbackConflict;
                    entry.ErrorMessage = "清理后目标值已被第三方程序或用户写入新值（" + live.DisplayValue + "），按安全策略绝不覆盖新值。";
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    conflictCount++;
                    details.Add("[冲突-保留新值] " + entry.OperationId + " (" + entry.SubKeyPath + "\\" + entry.ValueName + "): " + entry.ErrorMessage);
                    continue;
                }

                // Safe to restore exact byte-for-byte Preimage
                try
                {
                    if (entry.Preimage.ValueExists)
                    {
                        _registry.SetValueRaw(
                            entry.Hive,
                            entry.View,
                            entry.SubKeyPath,
                            entry.ValueName,
                            entry.Preimage.Kind,
                            entry.Preimage.GetRawBytes());
                        anyWrite = true;
                    }

                    var verify = _registry.ReadValue(entry.Hive, entry.View, entry.SubKeyPath, entry.ValueName);
                    if (verify == null || !entry.Preimage.MatchesSnapshot(verify))
                    {
                        throw new IOException("回滚写入后回读字节与前镜像不一致。");
                    }

                    entry.State = JournalEntryState.RolledBack;
                    entry.ErrorMessage = null;
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    rolledBackCount++;
                    details.Add("[已恢复] " + entry.OperationId + " (" + entry.SubKeyPath + "\\" + entry.ValueName + ")");
                }
                catch (Exception ex)
                {
                    entry.State = JournalEntryState.RollbackConflict;
                    entry.ErrorMessage = "回滚写入异常: " + ex.Message;
                    entry.UpdatedUtc = _env.UtcNow.ToString("O");
                    conflictCount++;
                    details.Add("[回滚失败] " + entry.OperationId + ": " + ex.Message);
                }
            }

            return anyWrite;
        }

        private string ReadCurrentWorkBuddyRawMarker()
        {
            string wb = _env.GetEnvironmentVariable("WORKBUDDY_CONFIG_DIR");
            if (string.IsNullOrWhiteSpace(wb)) wb = _env.GetEnvironmentVariable("CODEBUDDY_CONFIG_DIR");
            string configDir = !string.IsNullOrWhiteSpace(wb) ? wb.Trim() : Path.Combine(_env.UserProfilePath ?? string.Empty, ".workbuddy");
            string settingsPath = Path.Combine(configDir, "settings.json");
            if (!_fs.FileExists(settingsPath)) return null;
            try
            {
                var obj = StrictJson.ParseObject(_fs.ReadAllText(settingsPath));
                return StrictJson.GetString(obj, "officeFileAssociationsRepairMarker");
            }
            catch
            {
                return null;
            }
        }

        private bool IsCurrentlyDefaultForProduct(string ext, string productId, out string evidence)
        {
            evidence = null;
            IProductAdapter adapter = _adapters.FirstOrDefault(a => string.Equals(a.ProductId, productId, StringComparison.OrdinalIgnoreCase));
            if (adapter == null) return false;

            // Block on explicit defaults (UserChoiceLatest / UserChoice / direct extension Default).
            // Implicit sole-candidate fallbacks (where no UserChoice or other handler exists) are safe to remove.
            string ucBase = @"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\" + ext;
            string ucLatest = RegistryReadHelper.ReadFirstExistingValue(_registry, RegistryHiveKind.CurrentUser, ucBase + @"\UserChoiceLatest\ProgId", "ProgId")?.GetStringValueOrNull();
            if (adapter.IsProgIdOwnedByProduct(ucLatest, null))
            {
                evidence = "UserChoiceLatest=" + ucLatest;
                return true;
            }

            string uc = RegistryReadHelper.ReadFirstExistingValue(_registry, RegistryHiveKind.CurrentUser, ucBase + @"\UserChoice", "ProgId")?.GetStringValueOrNull();
            if (adapter.IsProgIdOwnedByProduct(uc, null))
            {
                evidence = "UserChoice=" + uc;
                return true;
            }

            string cuDef = RegistryReadHelper.ReadFirstExistingValue(_registry, RegistryHiveKind.CurrentUser, @"Software\Classes\" + ext, string.Empty)?.GetStringValueOrNull();
            if (adapter.IsProgIdOwnedByProduct(cuDef, null))
            {
                evidence = @"HKCU\Software\Classes\" + ext + " (Default)=" + cuDef;
                return true;
            }

            string lmDef = RegistryReadHelper.ReadFirstExistingValue(_registry, RegistryHiveKind.LocalMachine, @"Software\Classes\" + ext, string.Empty)?.GetStringValueOrNull();
            if (adapter.IsProgIdOwnedByProduct(lmDef, null))
            {
                evidence = @"HKLM\Software\Classes\" + ext + " (Default)=" + lmDef;
                return true;
            }

            return false;
        }

        private void TrySaveJournalQuietly(string journalPath, JournalDocument doc)
        {
            try
            {
                _journalStore.SaveAndVerify(journalPath, doc);
            }
            catch { }
        }
    }
}
