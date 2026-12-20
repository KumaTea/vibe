# Phase 2 proposal | Windows 10 and 11

**Recommend a portable C# WinForms application targeting .NET Framework 4.8.** Start unelevated, with a scan-only landing page and no resident component. Keep updates enabled and unrelated to cleanup. Build only after the safety tests below have fixtures. This document proposes behavior. No implementation or runtime benchmark was produced.

## Choose the deployment boundary

The supplied host inventory lists Framework 4.8 and csc.exe, WindowsDesktop 8.0.11 and 10.0.16, Windows PowerShell 5.1 and pwsh, with no .NET SDK or native compiler. Treat that as planning input. Cross-machine prerequisites, actual size, startup performance and compiler compatibility are [UNVERIFIED]. No downloads or runtime probes in this phase.

|Option|Footprint and Windows 10+ reach|Safety, review and maintenance|
|---|---|---|
|Framework 4.8 + WinForms|Small application payload when 4.8 is installed. Require explicit preflight on older Windows 10 images. Stop cleanly if missing.|Typed registry views, straightforward native interop and conventional UI. Restrict language features to the approved compiler. Test framework references and manifest before promising an SDK-free build.|
|Modern .NET 8 / 10 + WinForms|Framework-dependent distribution needs the corresponding Desktop Runtime. Self-contained publication increases distribution and servicing cost. Both runtimes are reported locally, SDK absent.|Strong test and packaging options. Prefer 10 if the distribution fleet already standardizes on it. Validate each target build and support horizon before selecting 8 or 10. A runtime alone cannot supply the SDK build workflow.|
|Native Win32, with optional WebView2|Potentially smallest native payload and direct API access. WebView2 adds runtime detection, processes and possible deployment dependency. No local native compiler reported.|Explicit handle, encoding, buffer and architecture management increases review effort. Web content and host bridge would add security boundaries for a simple list of values. Consider pure Win32 if the Framework prerequisite fails fleet tests.|
|Windows PowerShell 5.1 / PowerShell 7|Little script payload. Assume only 5.1 on baseline hosts pending testing. Treat 7 as separate.|Readable diagnostics. Execution policy, quoting, host bitness, provider conversions and consistent GUI cancellation complicate a transactional editor. Suitable for independent lab validation.|

Use a single signed desktop executable where feasible. Target the native view by default while explicitly opening both views on 64-bit systems. Verify x86 and x64 separately. ARM64 remains [UNVERIFIED] until tested. No shell extension, browser runtime, elevated daemon, network dependency or bundled updater. Measure cold start, idle memory, disk payload and scan duration on the oldest supported VM before setting a release budget.

## One inventory, different policies

Evidence references point to [the local forensic report](./analysis-report.md), especially R1, R1a, R2 and T1–T4. The baseline contains 71 distinct extension-to-ProgID edges. Each has two physical advertisements and 37 have a third. These are detection fixtures, never a blanket deletion list.

|Decision|WorkBuddy|Doubao|
|---|---|---|
|Identify installation|Correlate activation.record, versioned resources, root launcher and R2. Uninstall display can lag.|Resolve install directory, app executable, browser suffix and exact capabilities links. Never assume this profile's suffix elsewhere. Keep LinkRouter distinct.|
|Minimal file plan|Offer individual empty OpenWithProgids values. Include matching SupportedTypes and FileAssociations names for selected extensions when verified.|Separate six document groups, image, browser files and PDF. Resolve duplicate .htm, .html and .webp routes independently. Show remaining routes before approval.|
|Residual entries|Keep Applications command and NoOpenWith. Shared ProgIDs such as WorkBuddy.xls must survive partial cleanup.|Keep Applications NoOpenWith. Do not remove the browser HTM class when removing file routes while URL capabilities reference it.|
|Optional deeper cleanup|Only a fully unreferenced, verified user file class and dedicated empty registration may be offered after a second preview.|Only dedicated, unused handler leaves. Keep browser identity, browser protocol claims and StartMenuInternet by default. No broad deletion under Software\Doubao.|
|Re-trigger strategy|Preserve officeFileAssociationsRepairMarker and retry/claim state. Compare schema, active version, scope and mtime on rescan. Warn on change. Current-version suppression is conditional.|Compare Office and browser rows after upgrade or repair. Check image separately after profile/cloud refresh. No proven durable marker. Avoid editing cloud caches.|
|Optional integrations|Report sparse share package and self-heal separately. Exclude from initial mutation release.|Protect doubao, doubaoapp, App Paths and notification CLSID. No matched share package.|
|Updates|Display startup preference evidence separately from mandatory feed behavior and versioned staging.|Display Vulcan state and force prompt evidence only. No verified global disable control.|

## Proposed components and trust rules

1. **Reader.** Capture per-user SID, OS build, registry view, app identity/version, executable path and signer evidence where available. Read physical HKCU and HKLM separately. Use merged Classes only for diagnosis. Keep raw value bytes, type, name including unnamed default, presence, parent path and last-write observations. Never expand environment strings for backup. Never execute a registry command to identify it.
2. **Discovery.** Build a graph linking RegisteredApplications → capabilities → extension or scheme → ProgID → command, plus independent Applications, OpenWith, default, shell, COM, share and notification references. Compare normalized command targets with validated install roots. Reject path prefix lookalikes, unexpected redirection, mixed owners, inaccessible ancestry, unknown verbs or ambiguous identity. Text matching alone only creates a finding.
3. **Product rules.** Ship reviewed, versioned declarative profiles for known families, command formats, protected anchors and expected value types. Keep version-sensitive marker interpretation in a WorkBuddy adapter and dynamic suffix, viewer and browser grouping in a Doubao adapter. Unknown versions can scan and export redacted differences. Require rule review before enabling writes. No downloaded executable rules.
4. **Planner.** Group by product and extension, display exact hive/view/key/name/type/current and proposed data, references, rationale, residual routes, reversibility and expected reappearance. No default selection of optional features. Produce a deterministic plan identifier bound to snapshot, SID and rules. Apply only explicitly approved rows. Deduplicate shared view aliases without collapsing distinct redirected values.
5. **Verifier.** Re-read both views, query effective file and URL handlers and compare the graph before and after. Distinguish removed, retained by policy, stale plan, access denied, still advertised elsewhere and re-created by app. Never promise absence from an Explorer list solely because a registry row vanished.

## Safety contract

### Scan and dry-run

Read-only modes must open existing keys for query/enumeration only. No create-on-open, background task, association notification, app launch, file changes or automatic log export. Offer explicit local export with user paths redacted. Flag active repair/update activity and defer writes until stable. Never kill an app. HKLM remains report-only for the first release. No automatic elevation or HKCR writes.

Treat both `UserChoice` and `UserChoiceLatest`, including nested records, hashes, ACLs and URL equivalents as protected. Never write, remove, restore, emulate or reset them. Cross-check effective resolution through an OS association query such as AssocQueryStringW. If resolution is unclear or selected, block affected changes and offer Windows Default Apps settings followed by a fresh scan. Preserve direct extension defaults, fallback claims, OpenWithList/MRUList, Explorer FileExts history, ApplicationAssociationToasts and NoOpenWith. Adding NoOpenWith alone cannot be assumed to suppress explicit advertisements given R1/R2.

### Apply, recover and verify

- Require a user-selected local backup destination with private access. Before any mutation, write and re-read a versioned, integrity-checked journal including machine/user binding, product and OS version, rule version, actual view, exact preimages and expected postimages, ordering and recovery status. Preserve empty versus absent, REG_NONE, REG_BINARY, REG_MULTI_SZ, REG_EXPAND_SZ and unnamed values byte-for-byte. Limit collection to touched items. Never collect unrelated app data or protected hashes.
- Start with value-only removals. Exclude tree deletion in the first release. Never remove a shared extension, Applications parent, RegisteredApplications parent or broad vendor root. Defer any future class removal until all references, children, owner and security metadata can be backed up and restored safely. Enforce a hard protected-path denylist independent of adapter suggestions.
- Acquire one local operation lock. Recheck SID, version, marker, active defaults, ownership and exact old bytes immediately before each operation. Registry writers can race these checks. On drift or unexpected type, stop, rescan and require a new preview. Log intent durably, apply one change, read back, then mark committed. Work from advertisement edges inward. Never retry indefinitely.
- On failure, cancellation after writes or interrupted journal recovery, reverse only completed changes whose current data still equals the intended postimage. Treat uncertain in-flight actions by comparing both images. Never overwrite a newer third-party or app change. Report unresolved conflicts and verify recovery. Explicit undo uses identical checks. Reject foreign, corrupt or unsafe journals. A .reg export alone lacks these conflict and absence semantics.
- After a changed batch or rollback, issue one `SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, NULL, NULL)` and re-query. Avoid restarting Explorer or purging icon caches. Verify OS behavior and native signatures in a later authorized lab. A second scan after successful cleanup must yield no repeat operation on unchanged state.

### Persistence and updates are separate decisions

Default to manual rescan after upgrade and an optional reminder on next tool launch. If later requested, an independently removable per-user logon scan may notify only. No silent remediation, persistent watcher, ACL denial, marker forgery, fake policy, service interference or file patching. Avoid update races and repeated delete/recreate loops.

**Default update policy is preserve.** Association plans cannot invoke update actions. Exclude caches, executable names, service/task settings, network blocks and startup preferences from their write scope. Any future update blocking requires its own explicit opt-in, verified vendor control, version guard, separate risk disclosure, backup, undo and effectiveness test. Warn about security fixes and minimum-version lockout. Do not ship a master switch based on startupForceAutoUpdate, DISABLE_AUTOUPDATER, blocked-version files or vulcan_update_block_versions. Unsupported controls stay unavailable.

## Release gates

- Before enabling mutation, confirm T1/T2 on both OS families, separating automatic from user-initiated behavior. Record effective handlers for missing, competing, protected and intentionally selected defaults. Confirm current-user and machine conflicts, 32/64 aliases, inaccessible keys, partial family selection and all three dual routes.
- Use R1 as a golden fixture for 19 file ProgIDs, 53 unique extensions, 71 OpenWithProgids values, 71 file capability values and 37 SupportedTypes names. Compare refreshed installations before making a profile writable. Verify that all 13 browser URL claims, three deep links, notification handlers and uninstall commands survive a file-only plan.
- Inject denied access, write failure, interruption between operation and journal acknowledgement, app re-registration, backup corruption, missing parent and user change before undo. Require zero writes during scan/dry-run and exact restoration of uncontested preimages.
- Complete T3/T4 compatibility checks with ordinary updates enabled. Confirm share enumeration, notifications, remote service, private links, repair and an actual upgrade remain functional. Defer optional feature controls if runtime evidence is missing. Confirm framework and compiler availability separately on each supported image.

