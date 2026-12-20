# Windows association audit | 19 December 2026

**Both products advertise file handlers. No target-owned protected default was found.** WorkBuddy has a version-sensitive repair gate. Doubao exposes distinct browser, Office and image paths. Treat deletion of individual advertisements as reversible preference management. A past takeover, current effective handler and authorship of every registry write cannot be inferred from this snapshot.

## Evidence boundaries

Local Windows 11 x64, current profile [REDACTED]. Live means read from this host. Code means text extracted directly from the installed ASAR without executing it. Binary means literal strings at hexadecimal file offsets, weaker than a call trace. Logs establish particular past events only. No target process was started by the audit. No network, external references or registry edits. Initial sandbox registry access failed and LocalAppData was redirected. Host reads used explicit profile paths and unredirected registry queries.

Short paths throughout this report expand literally.

- U = `HKCU\Software`, M = `HKLM\Software`, C = `HKCU\Software\Classes`, V = `HKCU\Software\Microsoft\Windows\CurrentVersion`.
- W = `D:\Apps\WorkBuddy`, J = `D:\Apps\WorkBuddy\versions\5.13.2\resources\app.asar` internal `main/`, G = `[REDACTED]\.workbuddy`.
- D = `D:\Apps\Doubao`, B = `D:\Apps\Doubao\app\Doubao.dll` (341965200 bytes), L = `[REDACTED]\AppData\Local`, P = `[REDACTED]\AppData\Local\Doubao\User Data`.
- R below is the live registry ledger. Entries are relative to U. Registry32 and Registry64 produced the same relevant user values. No matching machine records in the corresponding scan. Shared views count once. HKLM service inventory is separate.

## R1 · Exact file routes

Each cell below encodes **two independently observed values per extension**. At `C\<extension>\OpenWithProgids` the ProgID is the value name with empty REG_SZ. At the corresponding `Capabilities\FileAssociations` key the extension is the value name and the ProgID is REG_SZ data. Resolve the exact capabilities root via R2 RegisteredApplications. WorkBuddy uses `C\WorkBuddy.Capabilities`, DoubaoHTM and DoubaoPDF share the StartMenuInternet root, and the other Doubao rows use their own AppProtocolHandlers roots. Every WorkBuddy extension also occurs as an empty REG_SZ name under `C\Applications\WorkBuddy.exe\SupportedTypes`. No corresponding Doubao SupportedTypes observed.

|Live ProgID under C|Count|Exact extensions|
|---|---:|---|
|`Doubao.CSV_`|1|.csv|
|`Doubao.Excel_`|2|.xls .xlsx|
|`Doubao.Html_`|2|.htm .html|
|`Doubao.Image`|16|.apng .avif .avifs .bmp .cur .dib .gif .ico .jfif .jpe .jpeg .jpg .png .rle .web .webp|
|`Doubao.Markdown_`|1|.md|
|`Doubao.PPT_`|1|.pptx|
|`Doubao.Word_`|2|.doc .docx|
|`DoubaoHTM.EXAMPLE234567234567234567A`|8|.htm .html .mhtml .shtml .svg .webp .xht .xhtml|
|`DoubaoPDF.EXAMPLE234567234567234567A`|1|.pdf|
|`WorkBuddy.audio`|4|.aac .m4a .mp3 .wav|
|`WorkBuddy.doc`|8|.doc .docm .docx .dot .dotm .dotx .wps .wpt|
|`WorkBuddy.html`|3|.html .mht .mhtml|
|`WorkBuddy.image`|5|.jpeg .jpg .png .svg .webp|
|`WorkBuddy.md`|1|.md|
|`WorkBuddy.pdf`|1|.pdf|
|`WorkBuddy.ppt`|6|.pot .potm .potx .ppt .pptm .pptx|
|`WorkBuddy.txt`|1|.txt|
|`WorkBuddy.xls`|7|.csv .xls .xlsm .xlsx .xlt .xltm .xltx|
|`WorkBuddy.xmind`|1|.xmind|

37 WorkBuddy routes across 37 extensions and 34 Doubao routes across 31 extensions give 53 distinct extensions overall. Doubao has dual routes for `.htm`, `.html` and `.webp`. Preserve the literal `.web` and `.avifs` spellings in detection. Both Applications keys carry empty `NoOpenWith` despite these advertisements. No matching direct extension default observed. R2 records executable commands, icons, all 13 browser URL claims, three private schemes and all matching toast values. A capability or toast alone proves neither invocation nor effective selection.

### R1a · Negative results and scope

- Read both physical hives/views using RegistryKey.OpenBaseKey. Recursed RegisteredApplications, Clients, Doubao, WorkBuddy, V-relative `Explorer\FileExts`, `ApplicationAssociationToasts`, `App Paths`, `Uninstall`, `Run`, `RunOnce`, `Shell Extensions` and Software-relative `Microsoft\Windows\Shell\Associations`. Matched key, value name or data against WorkBuddy, Doubao, 豆包, WbXdesk and the browser suffix. Inspected named trees in full. R2 excludes unrelated preference, telemetry and installer metadata.
- No matches under `V\Explorer\FileExts` (511 children, 421 OpenWithList, 307 OpenWithProgids, 140 UserChoice and 173 UserChoiceLatest keys counted recursively) or `U\Microsoft\Windows\Shell\Associations\UrlAssociations` (100 children, 13 UserChoice and 13 UserChoiceLatest). These counts cover all products. No matching Classes OpenWithList, Run/RunOnce or named top-level policy under `Software\Policies`. No WorkBuddy App Paths. No evidence here of Explorer MRU pollution by either name. No matching AllowSilentDefaultTakeOver value on these ProgIDs.
- Classes scan covered extension trees, Applications, CLSID, AppID, AppUserModelId, SystemFileAssociations, *, Directory (including Background), DesktopBackground, Folder, Drive, AllFilesystemObjects, MIME, PackagedCom and shell/shellex under other immediate classes. No attributable standalone Explorer verb, context-menu handler, preview/thumbnail extension or in-process shell server identified. R2 open commands are handler verbs. Doubao's LocalServer32 explicitly says `----AppNotificationActivated:`. Preserve it and both notification identities. `V\Notifications\Settings\WorkBuddy.WorkBuddy` also exists. `U\DoubaoImeIdentity` is a name match only, ownership [UNVERIFIED]. Leave untouched.
- Get-AppxPackage current user returned only `WorkBuddyShareTarget_5.13.2.0_neutral__fv0hcek9q9tbw`, Status Ok, `C:\Program Files\WindowsApps\WorkBuddyShareTarget_5.13.2.0_neutral__fv0hcek9q9tbw`. No matching Doubao package/share target. Get-AppxPackage -AllUsers returned Access is denied. [UNVERIFIED] Other users, opaque aliases, inaccessible objects and indirect GUID-only bindings. Confirm with authorized all-user enumeration and reverse CLSID/package/verb correlation in a test image.
- Win32_Service Name/PathName and Get-Service display names returned `WbXdeskSvc`, `WbXdeskSvc LocalSystem Service`, Auto, Running, `"[REDACTED]\.workbuddy\remote\Workbuddy Remote Service.exe"`. No matched update service or Doubao service. Get-ScheduledTask name, action executable and arguments found only `PcLauncher-WorkBuddy` invoking `C:\WINDOWS\System32\WindowsPowerShell\v1.0\powershell.exe` with `-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "[REDACTED]" -App WorkBuddy`. External launcher, no vendor attribution. No script content inspected. No matched vendor updater task. Keep both.

## WorkBuddy · provenance and persistence

**Installation.** `W\activation.record` reads `WB-ACTIVATION-1`, `5`, `healthy`, `5.13.2`, `-`, `0`. R2 uninstall display still says `WorkBuddy 5.12.3`. Use active paths for attribution. `G\logs\installer.log` session `install-15065250` says `cleaning current Open With / file association registry entries in HKLM` and likewise `HKCU`, `[DeepLink] register protocol=workbuddy exe=D:\Apps\WorkBuddy\WorkBuddy.exe` and `[WinShareTarget] register script exit=0`. Cleanup intent does not identify every write or prove that setup alone creates R1.

**Normal launch.** J `main-bootstrap.js` registers `repairOfficeFileAssociationsStep` as `post-ready.repair-office-file-associations`, noncritical, 30000 ms, background. `G\logs\main.log` at 2026-12-18T18:55:09.840Z says `step post-ready.repair-office-file-associations ok (2ms)` and at .974Z `office file association repair finished in background (136ms)`. These prove execution of the step, not a rewrite.

J `office-file-association-repair.js` provides the following call chain.

1. `runPackagedOfficeFileAssociationRepair` reads settings and the HKLM registered name. Query unavailable skips. `buildOfficeFileAssociationRepairPlan` consumes `office-os-open-whitelist.js`, normalizes, deduplicates and sorts. The live `G\settings.json` value `officeFileAssociationsRepairMarker` is exactly

   `v10:win32:5.13.2:D:\Apps\WorkBuddy\WorkBuddy.exe:D:\Apps\WorkBuddy\versions\5.13.2:WorkBuddy:user:1796234242000:aac,csv,doc,docm,docx,dot,dotm,dotx,html,jpeg,jpg,m4a,md,mht,mhtml,mp3,pdf,png,pot,potm,potx,ppt,pptm,pptx,svg,txt,wav,webp,wps,wpt,xls,xlsm,xlsx,xlt,xltm,xltx,xmind`

2. `repairOfficeFileAssociationsOnce` returns `skipped-development` for unpackaged builds and `skipped-current` on exact marker equality before checking actual route existence. `officeFileAssociationsRepairRetry` gates `skipped-backoff`. With the same marker, failure three and later set next retry to now + 86400000 ms. Success writes marker and clears retry. Both retry and `windowsDefaultOpenFallbackClaims` absent from the current settings key list.
3. `buildWindowsRegistryOps` writes NoOpenWith, deletes the Applications SupportedTypes subtree then rebuilds it, writes per-family descriptions, icons, commands and OpenWithProgids and deletes `AllowSilentDefaultTakeOver` on the ProgIDs. User scope adds RegisteredApplications and capabilities. Machine registration instead removes the corresponding user name and user capabilities tree while still building user routes. `applyRegistryOpsWithFallback` uses `windows-registry-native.js` (RegSetKeyValueW, RegDeleteKeyValueW, RegDeleteTreeW), falling back to reg.exe if writer construction throws. These are app actions, never audit actions.
4. Preserving an already matching marker should suppress this path after selective cleanup. Version, schema, platform, executable path or mtime, icon root, registered name, machine presence or extensions can invalidate it. No cloud step is required by this function. [UNVERIFIED] Other writers, actual same-version durability, settings reset/sync, install-only writes and `W\RepairApp.exe` effects. Test T1 below. Do not forge or lock the marker.

**Default selection.** J `im-window-host.js` contains `setWindowsDefaultOpenKindSilently` looping through extensions. J `default-open-handler.win32.js`, `createWindowsDefaultOpenHandlerStrategy` and `trySetAsDefaultSilently` require a fallback implementation. With one present they clear AllowSilentDefaultTakeOver. `isWindows11OrLater` uses `c=22e3`. At build 22000+ the usual silent path notifies and returns `unsupported`. Settings fallback uses `ms-settings:defaultapps` or registeredAppUser/Machine. On Windows 10 below that threshold it tries the default value of `C\.<extension>`, not a UserChoice hash write. It checks the resolved executable, records successful claims and attempts to restore the previous value on an ineffective change. This is a capability, not proof of automatic invocation.

Important exception: after repair returns `attempted`, including partial failure, `restoreClaimedWindowsFallbackDefaults` can repopulate missing extension defaults for stored claims and notify without the same build check. `G\settings.json` contains `officeMarkdownDefaultClaimAttempted=true`. No corresponding current main JS literal was found. [UNVERIFIED] Legacy origin, UI consent, cross-version claims and actual selection on either OS require T2. Preserve this flag.

**Share.** `W\WorkBuddyShareTarget.msix` member `AppxManifest.xml` declares `windows.shareTarget`, `SupportsAnyFileType`, StorageItems, Text, URI and Bitmap. Its comment says `only forwards .zip archives to the main app`. [UNVERIFIED] Actual filtering requires T3. `W\share-target\WorkBuddyShareTarget.exe`, `scripts\register.ps1` and `scripts\unregister.ps1` under the helper directory accompany it. J `index.js` ensureWinShareTarget and `registrar.js` ensureWinShareTargetRegistered check assets, build floor 19041, package version and signature, including `skip self-heal: msix sig=`. `G\logs\main.log` 2026-12-18T18:55:10.491Z confirms `already registered at current version; skip self-heal`. Removing the package alone risks re-registration. This is independent of R1.

### WorkBuddy updates

- J `update-service.win32.js` has `versionedFeedUrl`, `parseVersionedFeed`, `restoreVersionedUpdate`, `--wb-stage-and-activate` with ZIP, SHA256 and version, and `service failed; falling back to UAC stage-and-activate`. `W\WorkBuddyUpdateService.exe` exists, without matching SCM registration. `G\logs\update\native-stage-20261217.log` 19:40:54 reports `root-items staged count=31 version=5.13.2` and `stub-items staged count=2 version=5.13.2`. `G\logs\update\update-20261219.log` at 2026-12-18T18:55:09.571Z logs `Update service started, app.isPackaged=true, isProductionBuild=true`, then `fetchLatestVersion(versioned)` and `checkStartupForceAutoUpdate: no-hit reason=no-feed`. An in-app service log is insufficient evidence of an SCM service.
- Alternative installer path in that JS identifies `nsis-user`, `legacy-inno`, `WorkBuddy-Setup-`, `/S --updated /UPDATE=1` and `WORKBUDDY_UPDATE_INSTALL_DIR`. `W\versions\5.13.2\resources\scripts` contains `launch-update-progress.vbs` and `update-progress.ps1`. `blocked-update-versions.json`, `.blocked-version`, `win-install-failure.json` and `win-install-attempt.json` are code references for failure/version state. No evidence of a permanent user veto there.
- Live `L\@genieworkbuddy-desktop-updater\installer.exe` 469313176 bytes. `L\Temp\workbuddy-update-x64-workbuddy\versioned-x64` contains `WorkBuddy-Versioned-5.13.1.46203104.zip` (581174949 bytes) and `WorkBuddy-Versioned-5.13.2.46730741.zip` (580594848 bytes), each with a 205-byte .zip.json companion. Keep all. [UNVERIFIED] Current reuse, retention and actual service/elevation branch require T4.
- J `main-bootstrap.js` resolveStartupForceAutoPreference and readStartupForceAutoUpdateEnabled prioritize user `startupForceAutoUpdate`, remote `StartupForceAutoUpdateDefault`, cached `startupForceAutoUpdateSystemDefault`, then product base `updates.startupForceAutoUpdate`. Disabled releases `startup-auto-update-disabled`. ASAR `renderer/assets/use-claw-control-H3hrHcU7.js` gates UI on `ShowStartupForceAutoUpdateSetting`, `renderer/assets/workbuddy-provider-Dd0Q8cig.js` calls daemon configSet, and `renderer/assets/zh-cn-BLpttwtC.js` labels it “启动强制自动更新”. The same update log at 19:21:58.189Z says `hasShowSetting=false, hasDefaultKey=false` and `enabled=true source=product-base`.
- J `startup-force-auto-decision.js` decideStartupForceAuto checks enabled, build, architecture and newer feed then selects ready/downloading. J `update-service.js` includes startup deadline and ready auto-apply checks. Separate decideForceUpgrade checks manual build, `forceUpdate` true and productVersion/version with optional forceUpdateMessage. J `sidecar-manager.js` has `DISABLE_AUTOUPDATER` in child environment. [UNVERIFIED] Visible settings, mandatory enforcement, effect on background checks, enterprise policy or global disable switch require T4. A startup preference or child flag is insufficient evidence of global control.

## Doubao · provenance and persistence

**Live identity.** `D\Doubao.ini` contains `app`. `U\Doubao` values Version `2.40.20`, InstallDir `D:\Apps\Doubao\` and DataDir `[REDACTED]\AppData\Local\Doubao\User Data` distinguish product from `U\Doubao\BLBeacon` version `147.0.7727.149`. R2 points to app\Doubao.exe, not just the root stub. `FirstNotDefault` exists under U\Doubao. No conclusion about current defaults follows from that name.

**Three independent registration surfaces.** The following are binary clues, not a reconstructed execution trace.

|Surface|Observed registration and corresponding literals in B|Trigger assessment|
|---|---|---|
|Browser and PDF|R2 StartMenuInternet, InstallInfo ReinstallCommand `--make-default-browser`, shell commands `--single-argument %1`. B 0x12e00d24 `OpenWithProgids`, 0x12e00d44 `..\..\chrome\installer\util\shell_util.cc`, 0x12e00e82 `NoOpenWith`, 0x12e00f50 `DoubaoHTM` and 0x12e00f70 `DoubaoPDF`.|0x131365d1 `RefreshWindowsSystemItemsAfterInstallOrUpdate` suggests system refresh. [UNVERIFIED] Exact browser/PDF call site, ordinary launch, repair and upgrade behavior, T1.|
|Six Office/text families|R1 and R2 AppProtocolHandlers for Excel_, CSV_, PPT_, Word_, Html_, Markdown_. B 0x13136542 `find UpdateDidSuccessSwitch: `, 0x1313659e `RegisterOfficeFileAssociationsAfterInstallOrUpdate`. `D\uninstall.exe` 0x189658 `\OpenWithProgids` and 0x1896c0 `\AppProtocolHandlers\`.|Strong installation/update lead. [UNVERIFIED] Which subset gets written, version gating, ordinary restart and actual uninstall cleanup, T1.|
|Image viewer|R2 `--image-viewer-file="%1"`. B 0x129d5512 `..\..\aha\saman\chrome\browser\module\image_viewer\image_viewer_module.cc`, 0x129d5562 `UpdateFileAssociation`, 0x129d557e `InitCloudConfig`, 0x129d558e `enabled=`, 0x129d568c/56ba OnProfileWillChange and OnProfileUpdated, 0x129d585c `RegisterImageViewerFileAssociation` and 0x129d59e9 `UnregisterImageViewerFileAssociation`.|Both directions implemented as named paths. Profile and cloud refresh are plausible re-triggers. [UNVERIFIED] Ordering, default enablement, refresh overrides, and whether every launch writes, T1.|

`P\Default\cloud_config\cloud_config.json` contains only `saman_doubao_cli_exposed_office_config` with an empty object. `[REDACTED]\AppData\Roaming\Doubao\public_config.json` has only `text_picker` at top level. B near 0x128a12f6 contains `saman_image_viewer_config` in shared viewer context. No proof this is the association gate. `D\app\repair.exe` includes `request_repair_version` and `..\..\aha\saman\repair\app\win\repair_helper_win.cc`. No verified durable repair marker, user exclusion policy or association disable switch identified. Do not invent a local override.

**Default risk.** B 0x128738a7 `..\..\aha\saman\chrome\browser\utils\default_setting_utils_win.cc`, 0x128739c6 `CheckMissingUserChoiceRegistry`, 0x12873ac7 `SetUserChoiceAndHash` and 0x12873d68 `SetUserChoiceRegistry` indicate a direct protected-choice setting capability. Image module 0x129d5ace `SetAsDefaultImageViewer`, 0x129d5af9 `SetDefaultApplication fail. ext: `, 0x129d5b1b corresponding success and 0x129d5b40 `ms-settings:defaultapps?registeredAppUser=` suggest both programmatic and Settings paths. Browser utility 0x1284e5a3 `default_browser_utils_win.cc`. [UNVERIFIED] No proven linkage from unattended launch to these routines, no proven OS split, UserChoiceLatest support, consent history or success on Windows 10 or 11. T2 must distinguish attempts from effective changes.

### Doubao updates

- B 0x129bde04 `silent_update_biz_impl.cc`, 0x129be0e2 `manual_update_biz_impl.cc` and 0x129bdfc0 `force_update_biz_impl.cc` under `..\..\aha\saman\chrome\browser\update_biz\biz_impl`. 0x1285df90 `update_data_migration.cc`, 0x1285e0ff–0x1285e17a `update_downloads`, `manual_update_downloads`, `force_update_downloads` and `update_data\Doubao_update`, `update_data\Doubao_manual_update`, `update_data\Doubao_force_update`. 0x1285e1a8–0x1285e254 fetch, download and unpack events. 0x1285e529 `update_package_context.cc`. `D\app\update.exe` has `[vulcan_update]`, `..\..\aha\saman\update\updater\update_exe_win.cc`, `reg_install_dir: ` and `vulcan-updater-from-debug-version`. These identify the Vulcan helper and candidate stages. Cache strings are not proof of existing directories.
- B 0x128fe8c0 `force_update_config`, 0x128fe8d4 `OnForceUpdateConfigChanged`, 0x128fe905 `cloud_min_version: `, 0x128fe9e0 `saman.need_force_update_version`, 0x128feb47 `CheckForceUpdate`, 0x128feb90 `saman_update_address`, 0x128fee53 `need show update prompt window.`, 0x128fef65 `restart_update_prompt_time` and 0x128feff6 `saman::ForceUpdateModule::OnProfileUpdated`. Evidence supports a cloud minimum-version and prompt mechanism. [UNVERIFIED] Hard lockout, deferral limits, exact silent scheduling, feed precedence and replacement/relaunch process, T4.
- Live `P\Local State` has empty `saman.need_force_update_version`. `P\saman_update_info` has `vulcan_update_block_versions=[]`, `vulcan_update_is_running=false` and empty vulcan_update_ fields download_md5, from_version, installed_latest_version, latest_version_install_path and release_note. `update_replace_fail_ignore_version` and `win_restore_launch_ini_before_unlock` also exist. No evidence these are supported user controls. `P\update_data` is a zero-byte file. `P\Installer` contained applog.db2 (3725 bytes) and custom.db2 (16 bytes). No download-named child observed directly under P or payload under `L\Doubao\Application`. Preserve those records and `L\DoubaoLinkRouter\bin\2.40.20` for R2.
- B 0x13136bdb `autoupdatecheckenabled` and 0x12770130 `reenable-autoupdates` are isolated strings. Attribution to Vulcan [UNVERIFIED]. No confirmed user-facing master toggle, CLI/environment opt-out, sentinel file or policy from these materials. T4 required before treating any as functional.

## Disposition and outstanding verification

|Disposition|Exact scope|
|---|---|
|Candidate pollution if unwanted and unused|R1 OpenWithProgids values, corresponding file capability values and WorkBuddy SupportedTypes names. Only separately selected, unreferenced R2 file ProgIDs and registrations qualify for deeper removal.|
|Independent user decisions|Doubao browser URL claims and StartMenuInternet visibility, WorkBuddy Share Target, any actual default or intentionally selected file handler. Preserve by default.|
|Protected dependencies or OS state|All three private protocols, LinkRouter, App Paths, notification COM and identities, NoOpenWith, toast/MRU history, protected choices, installer metadata, services, launcher task, settings, updater helpers, caches and activation records. Never delete their common parent trees.|

**[UNVERIFIED] test plan, future isolated VMs only.** Use clean snapshots of Windows 10 and 11 with recorded builds, synthetic profiles and identical app versions. Record per-process registry writes, timestamps, before/after physical views, effective association query and Explorer UI. Restore the baseline between tests. No such experiments were run here.

- **T1** Separate setup before first run, first launch, second launch, selective removal with marker intact, offline/online restart, profile change, normal cloud refresh, repair, upgrade and uninstall. Check each R1 group, R2 roots and marker independently. Compare prior and current versions for legacy Markdown state. Repeat with machine registration and inspect private protocols. Correlate anonymous COM identities and all-user package inventory where authorized.
- **T2** Compare launch without interaction against explicit default requests in separate clones, with existing unrelated defaults and with no selection. Observe Settings prompts, protected-choice changes and resolved executable after restart. Include existing fallback claims and a missing class default. Do not synthesize protected values. A historical takeover on this host requires contemporaneous evidence.
- **T3** Observe share registration after missing/stale package in a clone, enumerate share hosts and try benign ZIP, text and image payloads. Verify notification, private link and manual open behavior before/after selective cleanup.
- **T4** Observe update idle, manual, startup and vendor-offered forced flows with supported UI settings on/off. Compare config refresh and restart, updater parentage, service/task registration, cache lifecycle, failed update recovery and post-upgrade registrations. A missing forced offer leaves enforcement unresolved.

## R2 · Live registry evidence ledger

Format `V relative-key |value name|RegistryValueKind|data`. V at line start means value record. Empty name is the default value. Empty final field means empty data. Expand relative paths under HKCU\Software. R1 factors out the repeated file values. Uninstall evidence is limited to identity, version and command.

~~~text
V RegisteredApplications |WorkBuddy|String|Software\Classes\WorkBuddy.Capabilities
V RegisteredApplications |Doubao.EXAMPLE234567234567234567A|String|Software\Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities
V RegisteredApplications |Doubao.Excel_|String|Software\Doubao\AppProtocolHandlers\Doubao.Excel_\Capabilities
V RegisteredApplications |Doubao.CSV_|String|Software\Doubao\AppProtocolHandlers\Doubao.CSV_\Capabilities
V RegisteredApplications |Doubao.PPT_|String|Software\Doubao\AppProtocolHandlers\Doubao.PPT_\Capabilities
V RegisteredApplications |Doubao.Word_|String|Software\Doubao\AppProtocolHandlers\Doubao.Word_\Capabilities
V RegisteredApplications |Doubao.Html_|String|Software\Doubao\AppProtocolHandlers\Doubao.Html_\Capabilities
V RegisteredApplications |Doubao.Markdown_|String|Software\Doubao\AppProtocolHandlers\Doubao.Markdown_\Capabilities
V RegisteredApplications |Doubao.Image|String|Software\Doubao\AppProtocolHandlers\Doubao.Image\Capabilities
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A ||String|豆包
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities |ApplicationDescription|String|豆包浏览器 是一款可高速运行网页和应用的网络浏览器。它快捷、稳定且易于使用。豆包浏览器 内置的防护恶意软件和网上诱骗的功能可让您更安全地浏览网页。
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,5
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities |ApplicationName|String|豆包浏览器
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\Startmenu |StartMenuInternet|String|Doubao.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |http|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |https|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |irc|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |mailto|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |mms|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |news|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |nntp|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |sms|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |smsto|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |snews|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |tel|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |urn|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\Capabilities\URLAssociations |webcal|String|DoubaoHTM.EXAMPLE234567234567234567A
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\DefaultIcon ||String|D:\Apps\Doubao\app\Doubao.exe,0
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\InstallInfo |ReinstallCommand|String|"D:\Apps\Doubao\app\Doubao.exe" --make-default-browser
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\InstallInfo |HideIconsCommand|String|"D:\Apps\Doubao\app\Doubao.exe" --hide-icons
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\InstallInfo |ShowIconsCommand|String|"D:\Apps\Doubao\app\Doubao.exe" --show-icons
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\InstallInfo |IconsVisible|DWord|1
V Clients\StartMenuInternet\Doubao.EXAMPLE234567234567234567A\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe"
V Doubao\AppProtocolHandlers\Doubao.CSV_\Capabilities |ApplicationName|String|
V Doubao\AppProtocolHandlers\Doubao.CSV_\Capabilities |ApplicationDescription|String|
V Doubao\AppProtocolHandlers\Doubao.Excel_\Capabilities |ApplicationName|String|
V Doubao\AppProtocolHandlers\Doubao.Excel_\Capabilities |ApplicationDescription|String|
V Doubao\AppProtocolHandlers\Doubao.Html_\Capabilities |ApplicationName|String|
V Doubao\AppProtocolHandlers\Doubao.Html_\Capabilities |ApplicationDescription|String|
V Doubao\AppProtocolHandlers\Doubao.Image\Capabilities |ApplicationName|String|豆包图片查看器
V Doubao\AppProtocolHandlers\Doubao.Image\Capabilities |ApplicationDescription|String|图片文件
V Doubao\AppProtocolHandlers\Doubao.Markdown_\Capabilities |ApplicationName|String|
V Doubao\AppProtocolHandlers\Doubao.Markdown_\Capabilities |ApplicationDescription|String|
V Doubao\AppProtocolHandlers\Doubao.PPT_\Capabilities |ApplicationName|String|
V Doubao\AppProtocolHandlers\Doubao.PPT_\Capabilities |ApplicationDescription|String|
V Doubao\AppProtocolHandlers\Doubao.Word_\Capabilities |ApplicationName|String|
V Doubao\AppProtocolHandlers\Doubao.Word_\Capabilities |ApplicationDescription|String|
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |workbuddy_workbuddy|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.pdf_.pdf|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.txt_.txt|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.image_.png|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.doc_.docx|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.md_.md|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.html_.html|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.xls_.xlsx|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.xls_.csv|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.image_.jpg|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.ppt_.pptx|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.image_.jpeg|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |WorkBuddy.doc_.doc|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |DoubaoHTM.EXAMPLE234567234567234567A_https|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |DoubaoHTM.EXAMPLE234567234567234567A_http|DWord|0
V Microsoft\Windows\CurrentVersion\ApplicationAssociationToasts |Doubao.Image_.png|DWord|0
V Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe ||String|D:\Apps\Doubao\app\Doubao.exe
V Microsoft\Windows\CurrentVersion\App Paths\Doubao.exe |Path|String|D:\Apps\Doubao\app
V Classes\Applications\Doubao.exe |NoOpenWith|String|
V Classes\Applications\WorkBuddy.exe |NoOpenWith|String|
V Classes\Applications\WorkBuddy.exe\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\AppUserModelId\d:.apps.doubao.app.doubao.exe |NotificationGUID|String|{7B0250C3-6212-4D0D-9B0F-834F51FE7105}
V Classes\AppUserModelId\{7B0250C3-6212-4D0D-9B0F-834F51FE7105} |DisplayName|ExpandString|豆包
V Classes\AppUserModelId\{7B0250C3-6212-4D0D-9B0F-834F51FE7105} |IconUri|ExpandString|D:\Apps\Doubao\app\icon.ico
V Classes\buddy-app\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\CLSID\{B8A67BE8-83D6-4C54-8891-BF0FD45B905D}\LocalServer32 ||String|"d:\apps\doubao\app\doubao.exe" ----AppNotificationActivated:
V Classes\doubao ||String|URL:doubao
V Classes\doubao |URL Protocol|String|
V Classes\doubao\Application |ApplicationName|String|豆包
V Classes\doubao\DefaultIcon ||String|"[REDACTED]\AppData\Local\DoubaoLinkRouter\bin\2.40.20\DoubaoLinkRouter.exe",0
V Classes\doubao\shell\open\command ||String|"[REDACTED]\AppData\Local\DoubaoLinkRouter\bin\2.40.20\DoubaoLinkRouter.exe" --single-argument %1
V Classes\Doubao.CSV_ ||String|豆包
V Classes\Doubao.CSV_\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,0
V Classes\Doubao.CSV_\Application |ApplicationName|String|豆包
V Classes\Doubao.CSV_\Application |ApplicationDescription|String|豆包
V Classes\Doubao.CSV_\DefaultIcon ||String|D:\Apps\Doubao\app\icon_file-csv-v2_colorful.ico
V Classes\Doubao.CSV_\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\Doubao.Excel_ ||String|豆包
V Classes\Doubao.Excel_\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,0
V Classes\Doubao.Excel_\Application |ApplicationName|String|豆包
V Classes\Doubao.Excel_\Application |ApplicationDescription|String|豆包
V Classes\Doubao.Excel_\DefaultIcon ||String|D:\Apps\Doubao\app\icon_file-excel-v2_colorful.ico
V Classes\Doubao.Excel_\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\Doubao.Html_ ||String|豆包
V Classes\Doubao.Html_\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,0
V Classes\Doubao.Html_\Application |ApplicationName|String|豆包
V Classes\Doubao.Html_\Application |ApplicationDescription|String|豆包
V Classes\Doubao.Html_\DefaultIcon ||String|D:\Apps\Doubao\app\doubao-code.ico
V Classes\Doubao.Html_\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\Doubao.Image ||String|图片文件
V Classes\Doubao.Image\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,0
V Classes\Doubao.Image\Application |ApplicationName|String|豆包图片查看器
V Classes\Doubao.Image\Application |ApplicationDescription|String|图片文件
V Classes\Doubao.Image\Application |AppUserModelId|String|Doubao.Image
V Classes\Doubao.Image\DefaultIcon ||String|D:\Apps\Doubao\app\image_viewer_icon.png
V Classes\Doubao.Image\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --image-viewer-file="%1"
V Classes\Doubao.Markdown_ ||String|豆包
V Classes\Doubao.Markdown_\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,0
V Classes\Doubao.Markdown_\Application |ApplicationName|String|豆包
V Classes\Doubao.Markdown_\Application |ApplicationDescription|String|豆包
V Classes\Doubao.Markdown_\DefaultIcon ||String|D:\Apps\Doubao\app\doubao-markdown.ico
V Classes\Doubao.Markdown_\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\Doubao.PPT_ ||String|豆包
V Classes\Doubao.PPT_\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,0
V Classes\Doubao.PPT_\Application |ApplicationName|String|豆包
V Classes\Doubao.PPT_\Application |ApplicationDescription|String|豆包
V Classes\Doubao.PPT_\DefaultIcon ||String|D:\Apps\Doubao\app\icon_file-ppt-v2_colorful.ico
V Classes\Doubao.PPT_\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\Doubao.Word_ ||String|豆包
V Classes\Doubao.Word_\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,0
V Classes\Doubao.Word_\Application |ApplicationName|String|豆包
V Classes\Doubao.Word_\Application |ApplicationDescription|String|豆包
V Classes\Doubao.Word_\DefaultIcon ||String|D:\Apps\Doubao\app\icon_file-word-v2_colorful.ico
V Classes\Doubao.Word_\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\doubaoapp ||String|URL:doubaoapp
V Classes\doubaoapp |URL Protocol|String|
V Classes\doubaoapp\Application |ApplicationName|String|豆包
V Classes\doubaoapp\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" -- --open-url="%1"
V Classes\DoubaoHTM.EXAMPLE234567234567234567A ||String|Doubao HTML Document
V Classes\DoubaoHTM.EXAMPLE234567234567234567A |AppUserModelId|String|Doubao.EXAMPLE234567234567234567A
V Classes\DoubaoHTM.EXAMPLE234567234567234567A\Application |AppUserModelId|String|Doubao.EXAMPLE234567234567234567A
V Classes\DoubaoHTM.EXAMPLE234567234567234567A\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,5
V Classes\DoubaoHTM.EXAMPLE234567234567234567A\Application |ApplicationName|String|豆包浏览器
V Classes\DoubaoHTM.EXAMPLE234567234567234567A\Application |ApplicationDescription|String|访问互联网
V Classes\DoubaoHTM.EXAMPLE234567234567234567A\Application |ApplicationCompany|String|The 豆包浏览器 Authors
V Classes\DoubaoHTM.EXAMPLE234567234567234567A\DefaultIcon ||String|D:\Apps\Doubao\app\Doubao.exe,3
V Classes\DoubaoHTM.EXAMPLE234567234567234567A\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\DoubaoPDF.EXAMPLE234567234567234567A ||String|Doubao PDF Document
V Classes\DoubaoPDF.EXAMPLE234567234567234567A |AppUserModelId|String|Doubao.EXAMPLE234567234567234567A
V Classes\DoubaoPDF.EXAMPLE234567234567234567A\Application |AppUserModelId|String|Doubao.EXAMPLE234567234567234567A
V Classes\DoubaoPDF.EXAMPLE234567234567234567A\Application |ApplicationIcon|String|D:\Apps\Doubao\app\Doubao.exe,5
V Classes\DoubaoPDF.EXAMPLE234567234567234567A\Application |ApplicationName|String|豆包浏览器
V Classes\DoubaoPDF.EXAMPLE234567234567234567A\Application |ApplicationDescription|String|访问互联网
V Classes\DoubaoPDF.EXAMPLE234567234567234567A\Application |ApplicationCompany|String|The 豆包浏览器 Authors
V Classes\DoubaoPDF.EXAMPLE234567234567234567A\DefaultIcon ||String|D:\Apps\Doubao\app\Doubao.exe,4
V Classes\DoubaoPDF.EXAMPLE234567234567234567A\shell\open\command ||String|"D:\Apps\Doubao\app\Doubao.exe" --single-argument %1
V Classes\workbuddy ||String|URL:workbuddy
V Classes\workbuddy |URL Protocol|String|
V Classes\workbuddy\DefaultIcon ||String|D:\Apps\WorkBuddy\WorkBuddy.exe
V Classes\workbuddy\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.audio ||String|WorkBuddy Document
V Classes\WorkBuddy.audio\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\audio.ico",0
V Classes\WorkBuddy.audio\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.Capabilities |ApplicationName|String|WorkBuddy
V Classes\WorkBuddy.Capabilities |ApplicationDescription|String|WorkBuddy
V Classes\WorkBuddy.doc ||String|WorkBuddy Document
V Classes\WorkBuddy.doc\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\doc.ico",0
V Classes\WorkBuddy.doc\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.html ||String|WorkBuddy Document
V Classes\WorkBuddy.html\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\html.ico",0
V Classes\WorkBuddy.html\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.image ||String|WorkBuddy Document
V Classes\WorkBuddy.image\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\image.ico",0
V Classes\WorkBuddy.image\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.md ||String|WorkBuddy Document
V Classes\WorkBuddy.md\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\md.ico",0
V Classes\WorkBuddy.md\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.pdf ||String|WorkBuddy Document
V Classes\WorkBuddy.pdf\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\pdf.ico",0
V Classes\WorkBuddy.pdf\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.ppt ||String|WorkBuddy Document
V Classes\WorkBuddy.ppt\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\ppt.ico",0
V Classes\WorkBuddy.ppt\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.txt ||String|WorkBuddy Document
V Classes\WorkBuddy.txt\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\txt.ico",0
V Classes\WorkBuddy.txt\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.xls ||String|WorkBuddy Document
V Classes\WorkBuddy.xls\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\xls.ico",0
V Classes\WorkBuddy.xls\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
V Classes\WorkBuddy.xmind ||String|WorkBuddy Document
V Classes\WorkBuddy.xmind\DefaultIcon ||String|"D:\Apps\WorkBuddy\versions\5.13.2\resources\file-icons\xmind.ico",0
V Classes\WorkBuddy.xmind\shell\open\command ||String|"D:\Apps\WorkBuddy\WorkBuddy.exe" "%1"
~~~
