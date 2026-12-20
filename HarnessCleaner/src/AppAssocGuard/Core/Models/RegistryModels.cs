using System;
using System.Text;

namespace AppAssocGuard.Core.Models
{
    public enum RegistryHiveKind
    {
        CurrentUser = 0,
        LocalMachine = 1
    }

    public enum RegistryViewKind
    {
        Registry64 = 0,
        Registry32 = 1
    }

    public enum RegistryValueKindEx
    {
        None = 0,          // REG_NONE (0)
        String = 1,        // REG_SZ (1)
        ExpandString = 2,  // REG_EXPAND_SZ (2)
        Binary = 3,        // REG_BINARY (3)
        DWord = 4,         // REG_DWORD (4)
        MultiString = 7,   // REG_MULTI_SZ (7)
        QWord = 11,        // REG_QWORD (11)
        Unknown = -1
    }

    public sealed class RegistryValueSnapshot
    {
        public RegistryHiveKind Hive { get; set; }
        public RegistryViewKind View { get; set; }
        public string SubKeyPath { get; set; }
        public string ValueName { get; set; } // "" means unnamed (Default) value
        public bool KeyExists { get; set; }
        public bool ValueExists { get; set; }
        public RegistryValueKindEx Kind { get; set; }
        public byte[] RawBytes { get; set; }
        public bool AccessDenied { get; set; }
        public string ErrorMessage { get; set; }

        public string DisplayValue
        {
            get
            {
                if (!KeyExists) return "<键不存在>";
                if (!ValueExists) return "<值不存在>";
                return FormatRawBytes(Kind, RawBytes);
            }
        }

        public string GetStringValueOrNull()
        {
            if (!KeyExists || !ValueExists) return null;
            if (Kind != RegistryValueKindEx.String && Kind != RegistryValueKindEx.ExpandString)
            {
                return null;
            }
            return DecodeUtf16String(RawBytes);
        }

        public int? GetDWordOrNull()
        {
            if (!KeyExists || !ValueExists || Kind != RegistryValueKindEx.DWord || RawBytes == null || RawBytes.Length < 4)
            {
                return null;
            }
            return BitConverter.ToInt32(RawBytes, 0);
        }

        public bool ByteEquals(RegistryValueSnapshot other)
        {
            if (other == null) return false;
            if (KeyExists != other.KeyExists || ValueExists != other.ValueExists) return false;
            if (!ValueExists) return true;
            if (Kind != other.Kind) return false;
            return AreBytesEqual(RawBytes, other.RawBytes);
        }

        public static bool AreBytesEqual(byte[] a, byte[] b)
        {
            if (ReferenceEquals(a, b)) return true;
            int lenA = a == null ? 0 : a.Length;
            int lenB = b == null ? 0 : b.Length;
            if (lenA != lenB) return false;
            for (int i = 0; i < lenA; i++)
            {
                if (a[i] != b[i]) return false;
            }
            return true;
        }

        public static byte[] EncodeUtf16String(string value)
        {
            string s = value ?? string.Empty;
            byte[] chars = Encoding.Unicode.GetBytes(s);
            byte[] withNull = new byte[chars.Length + 2];
            Buffer.BlockCopy(chars, 0, withNull, 0, chars.Length);
            return withNull;
        }

        public static string DecodeUtf16String(byte[] raw)
        {
            if (raw == null || raw.Length == 0) return string.Empty;
            int byteLen = raw.Length - (raw.Length % 2);
            string decoded = Encoding.Unicode.GetString(raw, 0, byteLen);
            int nullIdx = decoded.IndexOf('\0');
            if (nullIdx >= 0)
            {
                decoded = decoded.Substring(0, nullIdx);
            }
            return decoded;
        }

        public static string FormatRawBytes(RegistryValueKindEx kind, byte[] raw)
        {
            if (raw == null) raw = new byte[0];
            switch (kind)
            {
                case RegistryValueKindEx.String:
                case RegistryValueKindEx.ExpandString:
                    return DecodeUtf16String(raw);
                case RegistryValueKindEx.DWord:
                    return raw.Length >= 4 ? BitConverter.ToUInt32(raw, 0).ToString() : BitConverter.ToString(raw);
                case RegistryValueKindEx.QWord:
                    return raw.Length >= 8 ? BitConverter.ToUInt64(raw, 0).ToString() : BitConverter.ToString(raw);
                case RegistryValueKindEx.MultiString:
                    if (raw.Length < 2) return string.Empty;
                    string all = Encoding.Unicode.GetString(raw, 0, raw.Length - (raw.Length % 2));
                    return all.TrimEnd('\0').Replace("\0", " | ");
                case RegistryValueKindEx.None:
                    return raw.Length == 0 ? "<REG_NONE (0 bytes)>" : ("<REG_NONE: " + BitConverter.ToString(raw) + ">");
                default:
                    return raw.Length == 0 ? "<empty binary>" : BitConverter.ToString(raw);
            }
        }

        public static string FormatHivePrefix(RegistryHiveKind hive)
        {
            return hive == RegistryHiveKind.CurrentUser ? "HKCU" : "HKLM";
        }
    }
}
