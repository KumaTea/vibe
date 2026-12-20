using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Text;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Native
{
    /// <summary>
    /// Direct Win32 Advapi32 registry store preserving exact raw bytes, value kinds (including REG_NONE
    /// and unexpanded REG_EXPAND_SZ), unnamed default values, and explicit Registry64/Registry32 views.
    /// Read paths open strictly read-only; no key creation or tree deletion exists.
    /// </summary>
    public sealed class Win32RegistryStore : IRegistryStore
    {
        private static readonly IntPtr HKEY_CURRENT_USER = new IntPtr(unchecked((int)0x80000001));
        private static readonly IntPtr HKEY_LOCAL_MACHINE = new IntPtr(unchecked((int)0x80000002));

        private const int KEY_QUERY_VALUE = 0x0001;
        private const int KEY_SET_VALUE = 0x0002;
        private const int KEY_ENUMERATE_SUB_KEYS = 0x0008;
        private const int KEY_WOW64_64KEY = 0x0100;
        private const int KEY_WOW64_32KEY = 0x0200;

        private const int ERROR_SUCCESS = 0;
        private const int ERROR_FILE_NOT_FOUND = 2;
        private const int ERROR_ACCESS_DENIED = 5;
        private const int ERROR_MORE_DATA = 234;
        private const int ERROR_NO_MORE_ITEMS = 259;

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern int RegOpenKeyExW(
            IntPtr hKey,
            string lpSubKey,
            uint ulOptions,
            int samDesired,
            out IntPtr phkResult);

        [DllImport("advapi32.dll", SetLastError = false)]
        private static extern int RegCloseKey(IntPtr hKey);

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern int RegEnumKeyExW(
            IntPtr hKey,
            uint dwIndex,
            StringBuilder lpName,
            ref uint lpcchName,
            IntPtr lpReserved,
            IntPtr lpClass,
            IntPtr lpcchClass,
            IntPtr lpftLastWriteTime);

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern int RegEnumValueW(
            IntPtr hKey,
            uint dwIndex,
            StringBuilder lpValueName,
            ref uint lpcchValueName,
            IntPtr lpReserved,
            IntPtr lpType,
            IntPtr lpData,
            IntPtr lpcbData);

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern int RegQueryValueExW(
            IntPtr hKey,
            string lpValueName,
            IntPtr lpReserved,
            out uint lpType,
            byte[] lpData,
            ref uint lpcbData);

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern int RegSetValueExW(
            IntPtr hKey,
            string lpValueName,
            uint Reserved,
            uint dwType,
            byte[] lpData,
            uint cbData);

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern int RegDeleteValueW(
            IntPtr hKey,
            string lpValueName);

        public bool KeyExists(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            IntPtr hKey;
            int rc = RegOpenKeyExW(GetRootHandle(hive), subKeyPath ?? string.Empty, 0, KEY_QUERY_VALUE | GetViewFlag(view), out hKey);
            if (rc == ERROR_SUCCESS)
            {
                RegCloseKey(hKey);
                return true;
            }
            return false;
        }

        public string[] GetSubKeyNames(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            IntPtr hKey;
            int rc = RegOpenKeyExW(
                GetRootHandle(hive),
                subKeyPath ?? string.Empty,
                0,
                KEY_ENUMERATE_SUB_KEYS | GetViewFlag(view),
                out hKey);

            if (rc != ERROR_SUCCESS)
            {
                return new string[0];
            }

            try
            {
                var names = new List<string>();
                uint index = 0;
                var sb = new StringBuilder(512);
                while (true)
                {
                    uint len = (uint)sb.Capacity;
                    int enumRc = RegEnumKeyExW(hKey, index, sb, ref len, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
                    if (enumRc == ERROR_NO_MORE_ITEMS) break;
                    if (enumRc == ERROR_MORE_DATA)
                    {
                        sb.EnsureCapacity(sb.Capacity * 2);
                        continue;
                    }
                    if (enumRc != ERROR_SUCCESS) break;
                    names.Add(sb.ToString(0, (int)len));
                    index++;
                }
                return names.ToArray();
            }
            finally
            {
                RegCloseKey(hKey);
            }
        }

        public string[] GetValueNames(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath)
        {
            IntPtr hKey;
            int rc = RegOpenKeyExW(
                GetRootHandle(hive),
                subKeyPath ?? string.Empty,
                0,
                KEY_QUERY_VALUE | GetViewFlag(view),
                out hKey);

            if (rc != ERROR_SUCCESS)
            {
                return new string[0];
            }

            try
            {
                var names = new List<string>();
                uint index = 0;
                var sb = new StringBuilder(1024);
                while (true)
                {
                    uint len = (uint)sb.Capacity;
                    int enumRc = RegEnumValueW(hKey, index, sb, ref len, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
                    if (enumRc == ERROR_NO_MORE_ITEMS) break;
                    if (enumRc == ERROR_MORE_DATA)
                    {
                        sb.EnsureCapacity(sb.Capacity * 2);
                        continue;
                    }
                    if (enumRc != ERROR_SUCCESS) break;
                    names.Add(sb.ToString(0, (int)len));
                    index++;
                }
                return names.ToArray();
            }
            finally
            {
                RegCloseKey(hKey);
            }
        }

        public RegistryValueSnapshot ReadValue(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName)
        {
            string valName = valueName ?? string.Empty;
            var snap = new RegistryValueSnapshot
            {
                Hive = hive,
                View = view,
                SubKeyPath = subKeyPath ?? string.Empty,
                ValueName = valName,
                KeyExists = false,
                ValueExists = false,
                Kind = RegistryValueKindEx.None,
                RawBytes = new byte[0]
            };

            IntPtr hKey;
            int openRc = RegOpenKeyExW(
                GetRootHandle(hive),
                snap.SubKeyPath,
                0,
                KEY_QUERY_VALUE | GetViewFlag(view),
                out hKey);

            if (openRc == ERROR_FILE_NOT_FOUND)
            {
                return snap;
            }
            if (openRc == ERROR_ACCESS_DENIED)
            {
                snap.KeyExists = true;
                snap.AccessDenied = true;
                snap.ErrorMessage = "Access denied opening key.";
                return snap;
            }
            if (openRc != ERROR_SUCCESS)
            {
                snap.ErrorMessage = "RegOpenKeyExW failed with error " + openRc;
                return snap;
            }

            try
            {
                snap.KeyExists = true;
                uint regType = 0;
                uint cbData = 0;
                int qRc = RegQueryValueExW(hKey, valName, IntPtr.Zero, out regType, null, ref cbData);
                if (qRc == ERROR_FILE_NOT_FOUND)
                {
                    snap.ValueExists = false;
                    return snap;
                }
                if (qRc == ERROR_ACCESS_DENIED)
                {
                    snap.AccessDenied = true;
                    snap.ErrorMessage = "Access denied querying value.";
                    return snap;
                }
                if (qRc != ERROR_SUCCESS && qRc != ERROR_MORE_DATA)
                {
                    snap.ErrorMessage = "RegQueryValueExW size query failed with error " + qRc;
                    return snap;
                }

                byte[] buffer = cbData > 0 ? new byte[cbData] : new byte[0];
                if (cbData > 0)
                {
                    uint readLen = cbData;
                    qRc = RegQueryValueExW(hKey, valName, IntPtr.Zero, out regType, buffer, ref readLen);
                    if (qRc == ERROR_MORE_DATA)
                    {
                        buffer = new byte[readLen];
                        qRc = RegQueryValueExW(hKey, valName, IntPtr.Zero, out regType, buffer, ref readLen);
                    }
                    if (qRc != ERROR_SUCCESS)
                    {
                        snap.ErrorMessage = "RegQueryValueExW read failed with error " + qRc;
                        return snap;
                    }
                    if (readLen < buffer.Length)
                    {
                        Array.Resize(ref buffer, (int)readLen);
                    }
                }

                snap.ValueExists = true;
                snap.Kind = MapNativeKind(regType);
                snap.RawBytes = buffer;
                return snap;
            }
            finally
            {
                RegCloseKey(hKey);
            }
        }

        public void DeleteValue(RegistryHiveKind hive, RegistryViewKind view, string subKeyPath, string valueName)
        {
            IntPtr hKey;
            int openRc = RegOpenKeyExW(
                GetRootHandle(hive),
                subKeyPath ?? string.Empty,
                0,
                KEY_SET_VALUE | GetViewFlag(view),
                out hKey);

            if (openRc == ERROR_ACCESS_DENIED)
            {
                throw new UnauthorizedAccessException("拒绝访问注册表键: " + subKeyPath);
            }
            if (openRc != ERROR_SUCCESS)
            {
                throw new Win32Exception(openRc, "打开注册表键失败 (" + openRc + "): " + subKeyPath);
            }

            try
            {
                int delRc = RegDeleteValueW(hKey, valueName ?? string.Empty);
                if (delRc == ERROR_ACCESS_DENIED)
                {
                    throw new UnauthorizedAccessException("拒绝删除注册表值: " + subKeyPath + "\\" + valueName);
                }
                if (delRc != ERROR_SUCCESS)
                {
                    throw new Win32Exception(delRc, "删除注册表值失败 (" + delRc + "): " + subKeyPath + "\\" + valueName);
                }
            }
            finally
            {
                RegCloseKey(hKey);
            }
        }

        public void SetValueRaw(
            RegistryHiveKind hive,
            RegistryViewKind view,
            string subKeyPath,
            string valueName,
            RegistryValueKindEx kind,
            byte[] rawBytes)
        {
            IntPtr hKey;
            int openRc = RegOpenKeyExW(
                GetRootHandle(hive),
                subKeyPath ?? string.Empty,
                0,
                KEY_SET_VALUE | GetViewFlag(view),
                out hKey);

            if (openRc == ERROR_ACCESS_DENIED)
            {
                throw new UnauthorizedAccessException("拒绝访问注册表键: " + subKeyPath);
            }
            if (openRc != ERROR_SUCCESS)
            {
                throw new Win32Exception(openRc, "打开注册表键失败 (" + openRc + "): " + subKeyPath);
            }

            try
            {
                byte[] data = rawBytes ?? new byte[0];
                uint nativeType = MapToNativeKind(kind);
                int setRc = RegSetValueExW(hKey, valueName ?? string.Empty, 0, nativeType, data, (uint)data.Length);
                if (setRc == ERROR_ACCESS_DENIED)
                {
                    throw new UnauthorizedAccessException("拒绝写入注册表值: " + subKeyPath + "\\" + valueName);
                }
                if (setRc != ERROR_SUCCESS)
                {
                    throw new Win32Exception(setRc, "写入注册表值失败 (" + setRc + "): " + subKeyPath + "\\" + valueName);
                }
            }
            finally
            {
                RegCloseKey(hKey);
            }
        }

        private static IntPtr GetRootHandle(RegistryHiveKind hive)
        {
            return hive == RegistryHiveKind.CurrentUser ? HKEY_CURRENT_USER : HKEY_LOCAL_MACHINE;
        }

        private static int GetViewFlag(RegistryViewKind view)
        {
            return view == RegistryViewKind.Registry32 ? KEY_WOW64_32KEY : KEY_WOW64_64KEY;
        }

        private static RegistryValueKindEx MapNativeKind(uint nativeType)
        {
            switch (nativeType)
            {
                case 0: return RegistryValueKindEx.None;
                case 1: return RegistryValueKindEx.String;
                case 2: return RegistryValueKindEx.ExpandString;
                case 3: return RegistryValueKindEx.Binary;
                case 4: return RegistryValueKindEx.DWord;
                case 7: return RegistryValueKindEx.MultiString;
                case 11: return RegistryValueKindEx.QWord;
                default: return RegistryValueKindEx.Unknown;
            }
        }

        private static uint MapToNativeKind(RegistryValueKindEx kind)
        {
            switch (kind)
            {
                case RegistryValueKindEx.None: return 0;
                case RegistryValueKindEx.String: return 1;
                case RegistryValueKindEx.ExpandString: return 2;
                case RegistryValueKindEx.Binary: return 3;
                case RegistryValueKindEx.DWord: return 4;
                case RegistryValueKindEx.MultiString: return 7;
                case RegistryValueKindEx.QWord: return 11;
                default: return 3;
            }
        }
    }
}
