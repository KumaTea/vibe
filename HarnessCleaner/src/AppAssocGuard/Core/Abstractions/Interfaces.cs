using System;
using System.Collections.Generic;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Abstractions
{
    public interface IRegistryStore
    {
        bool KeyExists(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath);
        string[] GetSubKeyNames(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath);
        string[] GetValueNames(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath);
        RegistryValueSnapshot ReadValue(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName);

        // Value-only mutation contract (first release strictly forbids tree/key deletion).
        void DeleteValue(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName);
        void SetValueRaw(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName, RegistryValueKindEx kind, byte[] rawBytes);
    }

    public interface IFileSystem
    {
        bool FileExists(string path);
        bool DirectoryExists(string path);
        string ReadAllText(string path);
        DateTime? GetLastWriteTimeUtc(string path);
        string[] GetDirectories(string path);
        string[] GetFiles(string path, string searchPattern);
        void EnsurePrivateDirectory(string path);
        void WriteAllTextAtomic(string path, string content);
    }

    public interface IProcessChecker
    {
        IReadOnlyList<RunningProcessInfo> GetRunningProcesses(IEnumerable<string> processNamesWithoutExe);
    }

    public interface IAssociationQuery
    {
        EffectiveAssociationInfo QueryEffectiveFileHandler(string extension);
    }

    public interface IShellNotifier
    {
        void NotifyAssociationsChanged();
        void NotifyEnvironmentChanged();
    }

    public interface IEnvironmentContext
    {
        string CurrentUserSid { get; }
        string MachineName { get; }
        string OsVersionString { get; }
        int OsBuildNumber { get; }
        string UserProfilePath { get; }
        string LocalAppDataPath { get; }
        bool IsOs64Bit { get; }
        DateTime UtcNow { get; }
        string GetEnvironmentVariable(string name);
    }

    public interface IOperationLock
    {
        IDisposable Acquire(string lockName, TimeSpan timeout);
    }
}
