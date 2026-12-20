using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Tests.Fakes
{
    public sealed class FakeRegistryStore : IRegistryStore
    {
        private sealed class FakeKey
        {
            public Dictionary<string, FakeValue> Values { get; } = new Dictionary<string, FakeValue>(StringComparer.OrdinalIgnoreCase);
        }

        private sealed class FakeValue
        {
            public RegistryValueKindEx Kind { get; set; }
            public byte[] RawBytes { get; set; }
        }

        private readonly Dictionary<string, FakeKey> _keys = new Dictionary<string, FakeKey>(StringComparer.OrdinalIgnoreCase);
        private readonly HashSet<string> _distinct32Keys = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        public int WriteOperationCount { get; private set; }
        public int ReadOperationCount { get; private set; }
        public Action<RegistryHiveKind, RegistryViewKind, string, string> OnBeforeDeleteValue { get; set; }
        public Action<RegistryHiveKind, RegistryViewKind, string, string> OnBeforeSetValue { get; set; }

        private string MakeKeyAddress(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            string normPath = (subKeyPath ?? string.Empty).Trim().Trim('\\');
            // By default HKCU shares Registry64 and Registry32 unless explicitly marked distinct for 32-bit redirection tests
            string viewTag = (view == RegistryViewKind.Registry32 && _distinct32Keys.Contains(hive + "|" + normPath))
                ? "32"
                : "SHARED";
            return hive + "|" + viewTag + "|" + normPath;
        }

        public void SeedKey(RegistryHiveKind hive, string subKeyPath, bool distinct32View = false)
        {
            string norm = (subKeyPath ?? string.Empty).Trim().Trim('\\');
            if (distinct32View)
            {
                _distinct32Keys.Add(hive + "|" + norm);
            }
            string addr = MakeKeyAddress(hive, distinct32View ? RegistryViewKind.Registry32 : RegistryViewKind.Registry64, norm);
            if (!_keys.ContainsKey(addr))
            {
                _keys[addr] = new FakeKey();
            }

            // Ensure ancestor keys exist so GetSubKeyNames works cleanly
            string[] parts = norm.Split(new[] { '\\' }, StringSplitOptions.RemoveEmptyEntries);
            string cur = string.Empty;
            for (int i = 0; i < parts.Length - 1; i++)
            {
                cur = i == 0 ? parts[i] : cur + "\\" + parts[i];
                string ancAddr = MakeKeyAddress(hive, distinct32View ? RegistryViewKind.Registry32 : RegistryViewKind.Registry64, cur);
                if (!_keys.ContainsKey(ancAddr)) _keys[ancAddr] = new FakeKey();
            }
        }

        public void SeedStringValue(RegistryHiveKind hive, string subKeyPath, string valueName, string value, bool distinct32View = false)
        {
            SeedRawValue(hive, subKeyPath, valueName, RegistryValueKindEx.String, RegistryValueSnapshot.EncodeUtf16String(value), distinct32View);
        }

        public void SeedRawValue(RegistryHiveKind hive, string subKeyPath, string valueName, RegistryValueKindEx kind, byte[] rawBytes, bool distinct32View = false)
        {
            SeedKey(hive, subKeyPath, distinct32View);
            string addr = MakeKeyAddress(hive, distinct32View ? RegistryViewKind.Registry32 : RegistryViewKind.Registry64, subKeyPath);
            _keys[addr].Values[valueName ?? string.Empty] = new FakeValue
            {
                Kind = kind,
                RawBytes = rawBytes == null ? new byte[0] : (byte[])rawBytes.Clone()
            };
        }

        public void RemoveKeyForTest(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            string addr = MakeKeyAddress(hive, view, subKeyPath);
            _keys.Remove(addr);
        }

        public void ResetCounters()
        {
            WriteOperationCount = 0;
            ReadOperationCount = 0;
        }

        public bool KeyExists(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            ReadOperationCount++;
            return _keys.ContainsKey(MakeKeyAddress(hive, view, subKeyPath));
        }

        public string[] GetSubKeyNames(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            ReadOperationCount++;
            string normParent = (subKeyPath ?? string.Empty).Trim().Trim('\\');
            string prefix = string.IsNullOrEmpty(normParent) ? string.Empty : (normParent + "\\");
            var children = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

            foreach (string fullAddr in _keys.Keys)
            {
                string[] parts = fullAddr.Split(new[] { '|' }, 3);
                if (parts.Length < 3) continue;
                if (!string.Equals(parts[0], hive.ToString(), StringComparison.OrdinalIgnoreCase)) continue;
                bool is32Entry = parts[1] == "32";
                if (is32Entry && view != RegistryViewKind.Registry32) continue;

                string p = parts[2];
                if (string.IsNullOrEmpty(prefix))
                {
                    int sep = p.IndexOf('\\');
                    children.Add(sep >= 0 ? p.Substring(0, sep) : p);
                }
                else if (p.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) && p.Length > prefix.Length)
                {
                    string rem = p.Substring(prefix.Length);
                    int sep = rem.IndexOf('\\');
                    children.Add(sep >= 0 ? rem.Substring(0, sep) : rem);
                }
            }
            return children.OrderBy(x => x, StringComparer.OrdinalIgnoreCase).ToArray();
        }

        public string[] GetValueNames(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            ReadOperationCount++;
            string addr = MakeKeyAddress(hive, view, subKeyPath);
            if (!_keys.TryGetValue(addr, out FakeKey key)) return new string[0];
            return key.Values.Keys.OrderBy(x => x, StringComparer.OrdinalIgnoreCase).ToArray();
        }

        public RegistryValueSnapshot ReadValue(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName)
        {
            ReadOperationCount++;
            string valName = valueName ?? string.Empty;
            string addr = MakeKeyAddress(hive, view, subKeyPath);
            if (!_keys.TryGetValue(addr, out FakeKey key))
            {
                return new RegistryValueSnapshot
                {
                    Hive = hive,
                    View = view,
                    SubKeyPath = subKeyPath,
                    ValueName = valName,
                    KeyExists = false,
                    ValueExists = false,
                    Kind = RegistryValueKindEx.None,
                    RawBytes = new byte[0]
                };
            }

            if (!key.Values.TryGetValue(valName, out FakeValue v))
            {
                return new RegistryValueSnapshot
                {
                    Hive = hive,
                    View = view,
                    SubKeyPath = subKeyPath,
                    ValueName = valName,
                    KeyExists = true,
                    ValueExists = false,
                    Kind = RegistryValueKindEx.None,
                    RawBytes = new byte[0]
                };
            }

            return new RegistryValueSnapshot
            {
                Hive = hive,
                View = view,
                SubKeyPath = subKeyPath,
                ValueName = valName,
                KeyExists = true,
                ValueExists = true,
                Kind = v.Kind,
                RawBytes = (byte[])v.RawBytes.Clone()
            };
        }

        public void DeleteValue(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName)
        {
            OnBeforeDeleteValue?.Invoke(hive, view, subKeyPath, valueName);
            WriteOperationCount++;
            string addr = MakeKeyAddress(hive, view, subKeyPath);
            if (!_keys.TryGetValue(addr, out FakeKey key))
            {
                throw new InvalidOperationException("Key not found: " + subKeyPath);
            }
            if (!key.Values.Remove(valueName ?? string.Empty))
            {
                throw new InvalidOperationException("Value not found: " + subKeyPath + "\\" + valueName);
            }
        }

        public void SetValueRaw(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName, RegistryValueKindEx kind, byte[] rawBytes)
        {
            OnBeforeSetValue?.Invoke(hive, view, subKeyPath, valueName);
            WriteOperationCount++;
            string addr = MakeKeyAddress(hive, view, subKeyPath);
            if (!_keys.TryGetValue(addr, out FakeKey key))
            {
                throw new InvalidOperationException("Key not found: " + subKeyPath);
            }
            key.Values[valueName ?? string.Empty] = new FakeValue
            {
                Kind = kind,
                RawBytes = rawBytes == null ? new byte[0] : (byte[])rawBytes.Clone()
            };
        }
    }

    public sealed class FakeFileSystem : IFileSystem
    {
        private readonly Dictionary<string, string> _files = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        private readonly Dictionary<string, DateTime> _mtimes = new Dictionary<string, DateTime>(StringComparer.OrdinalIgnoreCase);
        private readonly HashSet<string> _dirs = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        public int WriteCount { get; private set; }
        public Action<string> OnBeforeWrite { get; set; }

        public void SeedFile(string path, string content, DateTime? lastWriteUtc = null)
        {
            string norm = Norm(path);
            _files[norm] = content ?? string.Empty;
            if (lastWriteUtc.HasValue) _mtimes[norm] = lastWriteUtc.Value;
            string dir = Path.GetDirectoryName(norm);
            while (!string.IsNullOrEmpty(dir))
            {
                _dirs.Add(dir);
                dir = Path.GetDirectoryName(dir);
            }
        }

        public void ResetCounters() => WriteCount = 0;

        public bool FileExists(string path) => !string.IsNullOrEmpty(path) && _files.ContainsKey(Norm(path));
        public bool DirectoryExists(string path) => !string.IsNullOrEmpty(path) && _dirs.Contains(Norm(path));
        public string ReadAllText(string path) => _files[Norm(path)];
        public DateTime? GetLastWriteTimeUtc(string path) => _mtimes.TryGetValue(Norm(path), out DateTime dt) ? dt : (DateTime?)null;

        public string[] GetDirectories(string path)
        {
            string norm = Norm(path);
            return _dirs.Where(d => string.Equals(Path.GetDirectoryName(d), norm, StringComparison.OrdinalIgnoreCase)).ToArray();
        }

        public string[] GetFiles(string path, string searchPattern)
        {
            string norm = Norm(path);
            string suffix = searchPattern != null && searchPattern.StartsWith("*") ? searchPattern.Substring(1) : string.Empty;
            return _files.Keys
                .Where(f => string.Equals(Path.GetDirectoryName(f), norm, StringComparison.OrdinalIgnoreCase) &&
                            (string.IsNullOrEmpty(suffix) || f.EndsWith(suffix, StringComparison.OrdinalIgnoreCase)))
                .ToArray();
        }

        public void EnsurePrivateDirectory(string path)
        {
            if (!string.IsNullOrEmpty(path)) _dirs.Add(Norm(path));
        }

        public void WriteAllTextAtomic(string path, string content)
        {
            OnBeforeWrite?.Invoke(path);
            WriteCount++;
            SeedFile(path, content, DateTime.UtcNow);
        }

        private static string Norm(string p) => p.Trim().TrimEnd('\\');
    }

    public sealed class FakeProcessChecker : IProcessChecker
    {
        public List<RunningProcessInfo> Running { get; } = new List<RunningProcessInfo>();

        public IReadOnlyList<RunningProcessInfo> GetRunningProcesses(IEnumerable<string> processNamesWithoutExe)
        {
            var wanted = new HashSet<string>(processNamesWithoutExe ?? Enumerable.Empty<string>(), StringComparer.OrdinalIgnoreCase);
            return Running.Where(p => wanted.Contains(p.ProcessName)).ToList();
        }
    }

    public sealed class FakeAssociationQuery : IAssociationQuery
    {
        public Dictionary<string, EffectiveAssociationInfo> Defaults { get; } = new Dictionary<string, EffectiveAssociationInfo>(StringComparer.OrdinalIgnoreCase);

        public EffectiveAssociationInfo QueryEffectiveFileHandler(string extension)
        {
            if (Defaults.TryGetValue(extension, out EffectiveAssociationInfo info)) return info;
            return new EffectiveAssociationInfo
            {
                Extension = extension,
                EffectiveProgId = "SystemDefault." + extension.TrimStart('.'),
                EffectiveExecutable = @"C:\Windows\notepad.exe",
                FriendlyAppName = "Notepad",
                QuerySucceeded = true
            };
        }
    }

    public sealed class FakeShellNotifier : IShellNotifier
    {
        public int NotifyCount { get; private set; }
        public int EnvNotifyCount { get; private set; }
        public void NotifyAssociationsChanged() => NotifyCount++;
        public void NotifyEnvironmentChanged() => EnvNotifyCount++;
    }

    public sealed class FakeEnvironmentContext : IEnvironmentContext
    {
        public string CurrentUserSid { get; set; } = "S-1-5-21-1000-2000-3000-1001";
        public string MachineName { get; set; } = "TEST-HOST-W11";
        public string OsVersionString { get; set; } = "Windows 11 Pro (Build 26100)";
        public int OsBuildNumber { get; set; } = 26100;
        public string UserProfilePath { get; set; } = @"C:\Users\testuser";
        public string LocalAppDataPath { get; set; } = @"C:\Users\testuser\AppData\Local";
        public bool IsOs64Bit { get; set; } = true;
        public DateTime UtcNow { get; set; } = new DateTime(2026, 12, 20, 1, 0, 0, DateTimeKind.Utc);
        public Dictionary<string, string> EnvVars { get; } = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

        public string GetEnvironmentVariable(string name) => EnvVars.TryGetValue(name, out string v) ? v : null;
    }

    public sealed class FakeOperationLock : IOperationLock
    {
        public IDisposable Acquire(string lockName, TimeSpan timeout) => new DummyDisposable();

        private sealed class DummyDisposable : IDisposable
        {
            public void Dispose() { }
        }
    }
}
