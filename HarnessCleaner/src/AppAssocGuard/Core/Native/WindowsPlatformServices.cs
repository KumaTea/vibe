using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Native
{
    public sealed class ShlwapiAssociationQuery : IAssociationQuery
    {
        private const uint ASSOCF_NONE = 0x00000000;
        private const uint ASSOCF_NOTRUNCATE = 0x00000020;

        private const int ASSOCSTR_EXECUTABLE = 2;
        private const int ASSOCSTR_FRIENDLYAPPNAME = 4;
        private const int ASSOCSTR_PROGID = 20;

        [DllImport("shlwapi.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern uint AssocQueryStringW(
            uint flags,
            int str,
            string pszAssoc,
            string pszExtra,
            StringBuilder pszOut,
            ref uint pcchOut);

        public EffectiveAssociationInfo QueryEffectiveFileHandler(string extension)
        {
            var info = new EffectiveAssociationInfo
            {
                Extension = extension,
                QuerySucceeded = false
            };

            if (string.IsNullOrWhiteSpace(extension)) return info;

            string progId = QueryString(ASSOCSTR_PROGID, extension);
            string exe = QueryString(ASSOCSTR_EXECUTABLE, extension);
            string friendly = QueryString(ASSOCSTR_FRIENDLYAPPNAME, extension);

            info.EffectiveProgId = progId;
            info.EffectiveExecutable = exe;
            info.FriendlyAppName = friendly;
            info.QuerySucceeded = !string.IsNullOrEmpty(progId) || !string.IsNullOrEmpty(exe);
            return info;
        }

        private static string QueryString(int assocStr, string ext)
        {
            try
            {
                uint length = 0;
                uint hr = AssocQueryStringW(ASSOCF_NOTRUNCATE, assocStr, ext, "open", null, ref length);
                if (length == 0)
                {
                    hr = AssocQueryStringW(ASSOCF_NOTRUNCATE, assocStr, ext, null, null, ref length);
                    if (length == 0) return null;
                }

                var sb = new StringBuilder((int)length + 1);
                hr = AssocQueryStringW(ASSOCF_NONE, assocStr, ext, "open", sb, ref length);
                if (hr != 0)
                {
                    length = (uint)sb.Capacity;
                    hr = AssocQueryStringW(ASSOCF_NONE, assocStr, ext, null, sb, ref length);
                }
                return hr == 0 ? sb.ToString() : null;
            }
            catch
            {
                return null;
            }
        }
    }

    public sealed class Shell32Notifier : IShellNotifier
    {
        private const uint SHCNE_ASSOCCHANGED = 0x08000000;
        private const uint SHCNF_IDLIST = 0x0000;
        private static readonly IntPtr HWND_BROADCAST = new IntPtr(0xFFFF);
        private const uint WM_SETTINGCHANGE = 0x001A;
        private const uint SMTO_ABORTIFHUNG = 0x0002;

        [DllImport("shell32.dll", SetLastError = false)]
        private static extern void SHChangeNotify(uint wEventId, uint uFlags, IntPtr dwItem1, IntPtr dwItem2);

        [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern IntPtr SendMessageTimeoutW(
            IntPtr hWnd,
            uint msg,
            UIntPtr wParam,
            string lParam,
            uint fuFlags,
            uint uTimeout,
            out UIntPtr lpdwResult);

        public void NotifyAssociationsChanged()
        {
            SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, IntPtr.Zero, IntPtr.Zero);
        }

        public void NotifyEnvironmentChanged()
        {
            try
            {
                SendMessageTimeoutW(
                    HWND_BROADCAST,
                    WM_SETTINGCHANGE,
                    UIntPtr.Zero,
                    "Environment",
                    SMTO_ABORTIFHUNG,
                    2000,
                    out UIntPtr _);
            }
            catch { }
        }
    }

    public sealed class WindowsFileSystem : IFileSystem
    {
        public bool FileExists(string path) => !string.IsNullOrWhiteSpace(path) && File.Exists(path);
        public bool DirectoryExists(string path) => !string.IsNullOrWhiteSpace(path) && Directory.Exists(path);
        public string ReadAllText(string path) => File.ReadAllText(path, Encoding.UTF8);

        public DateTime? GetLastWriteTimeUtc(string path)
        {
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path)) return null;
            return File.GetLastWriteTimeUtc(path);
        }

        public string[] GetDirectories(string path)
        {
            if (string.IsNullOrWhiteSpace(path) || !Directory.Exists(path)) return new string[0];
            return Directory.GetDirectories(path);
        }

        public string[] GetFiles(string path, string searchPattern)
        {
            if (string.IsNullOrWhiteSpace(path) || !Directory.Exists(path)) return new string[0];
            return Directory.GetFiles(path, searchPattern);
        }

        public void EnsurePrivateDirectory(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return;
            bool created = !Directory.Exists(path);
            Directory.CreateDirectory(path);
            if (created)
            {
                try
                {
                    SecurityIdentifier currentSid = WindowsIdentity.GetCurrent().User;
                    if (currentSid != null)
                    {
                        var ds = new DirectorySecurity();
                        ds.SetAccessRuleProtection(isProtected: true, preserveInheritance: false);
                        ds.AddAccessRule(new FileSystemAccessRule(
                            currentSid,
                            FileSystemRights.FullControl,
                            InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                            PropagationFlags.None,
                            AccessControlType.Allow));
                        ds.AddAccessRule(new FileSystemAccessRule(
                            new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null),
                            FileSystemRights.FullControl,
                            InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
                            PropagationFlags.None,
                            AccessControlType.Allow));
                        Directory.SetAccessControl(path, ds);
                    }
                }
                catch
                {
                    // Best-effort private ACL (e.g. non-NTFS volume may ignore ACL)
                }
            }
        }

        public void WriteAllTextAtomic(string path, string content)
        {
            string dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir))
            {
                Directory.CreateDirectory(dir);
            }

            string tmp = path + "." + Guid.NewGuid().ToString("N").Substring(0, 8) + ".tmp";
            try
            {
                using (var fs = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                using (var sw = new StreamWriter(fs, new UTF8Encoding(encoderShouldEmitUTF8Identifier: false)))
                {
                    sw.Write(content);
                    sw.Flush();
                    fs.Flush(flushToDisk: true);
                }

                if (File.Exists(path))
                {
                    File.Replace(tmp, path, destinationBackupFileName: null, ignoreMetadataErrors: true);
                }
                else
                {
                    File.Move(tmp, path);
                }
            }
            finally
            {
                try
                {
                    if (File.Exists(tmp)) File.Delete(tmp);
                }
                catch { }
            }
        }
    }

    public sealed class WindowsProcessChecker : IProcessChecker
    {
        public IReadOnlyList<RunningProcessInfo> GetRunningProcesses(IEnumerable<string> processNamesWithoutExe)
        {
            var result = new List<RunningProcessInfo>();
            if (processNamesWithoutExe == null) return result;

            foreach (string name in processNamesWithoutExe)
            {
                if (string.IsNullOrWhiteSpace(name)) continue;
                try
                {
                    Process[] procs = Process.GetProcessesByName(name);
                    foreach (Process p in procs)
                    {
                        try
                        {
                            string exePath = null;
                            try { exePath = p.MainModule?.FileName; } catch { }
                            result.Add(new RunningProcessInfo
                            {
                                ProcessName = p.ProcessName,
                                Pid = p.Id,
                                ExecutablePath = exePath
                            });
                        }
                        finally
                        {
                            p.Dispose();
                        }
                    }
                }
                catch { }
            }
            return result;
        }
    }

    public sealed class WindowsEnvironmentContext : IEnvironmentContext
    {
        private readonly string _sid;
        private readonly string _osVersion;
        private readonly int _osBuild;

        public WindowsEnvironmentContext(IRegistryStore registry = null)
        {
            try
            {
                _sid = WindowsIdentity.GetCurrent()?.User?.Value ?? "UNKNOWN-SID";
            }
            catch
            {
                _sid = "UNKNOWN-SID";
            }

            // Read true Windows build from HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion (read-only)
            int build = Environment.OSVersion.Version.Build;
            string productName = Environment.OSVersion.VersionString;
            string ubr = null;
            if (registry != null)
            {
                string buildStr = registry.ReadValue(
                    RegistryHiveKind.LocalMachine, RegistryViewKind.Registry64,
                    @"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "CurrentBuildNumber")?.GetStringValueOrNull();
                if (int.TryParse(buildStr, out int parsedBuild))
                {
                    build = parsedBuild;
                }

                string prod = registry.ReadValue(
                    RegistryHiveKind.LocalMachine, RegistryViewKind.Registry64,
                    @"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "ProductName")?.GetStringValueOrNull();
                int? ubrNum = registry.ReadValue(
                    RegistryHiveKind.LocalMachine, RegistryViewKind.Registry64,
                    @"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "UBR")?.GetDWordOrNull();
                if (ubrNum.HasValue) ubr = ubrNum.Value.ToString();

                if (!string.IsNullOrEmpty(prod))
                {
                    if (build >= 22000 && prod.IndexOf("Windows 10", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        prod = prod.Replace("Windows 10", "Windows 11");
                    }
                    productName = prod + " (Build " + build + (ubr != null ? "." + ubr : "") + ")";
                }
            }

            _osBuild = build;
            _osVersion = productName;
        }

        public string CurrentUserSid => _sid;
        public string MachineName => Environment.MachineName;
        public string OsVersionString => _osVersion;
        public int OsBuildNumber => _osBuild;
        public string UserProfilePath => Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        public string LocalAppDataPath => Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        public bool IsOs64Bit => Environment.Is64BitOperatingSystem;
        public DateTime UtcNow => DateTime.UtcNow;
        public string GetEnvironmentVariable(string name) => Environment.GetEnvironmentVariable(name);
    }

    public sealed class MutexOperationLock : IOperationLock
    {
        public IDisposable Acquire(string lockName, TimeSpan timeout)
        {
            string safeName = (lockName ?? "Local\\AppAssocGuard_Lock").Replace("/", "_");
            Mutex mutex = new Mutex(false, safeName);
            bool acquired = false;
            try
            {
                try
                {
                    acquired = mutex.WaitOne(timeout);
                }
                catch (AbandonedMutexException)
                {
                    acquired = true;
                }

                if (!acquired)
                {
                    mutex.Dispose();
                    throw new TimeoutException("另一个 AppAssocGuard 写入/回滚操作正在进行中，请稍后重试。");
                }
                return new Releaser(mutex);
            }
            catch
            {
                if (!acquired) mutex.Dispose();
                throw;
            }
        }

        private sealed class Releaser : IDisposable
        {
            private Mutex _mutex;

            public Releaser(Mutex mutex)
            {
                _mutex = mutex;
            }

            public void Dispose()
            {
                Mutex m = Interlocked.Exchange(ref _mutex, null);
                if (m != null)
                {
                    try { m.ReleaseMutex(); } catch { }
                    m.Dispose();
                }
            }
        }
    }
}
