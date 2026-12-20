using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;

namespace AppAssocGuard.Core.Native
{
    /// <summary>
    /// Zero-embedded-icon dynamic icon loader.
    /// Extracts icons at runtime from installed target binaries (.exe/.ico) or Windows system DLLs
    /// (Shell32.dll SHGetStockIconInfo / ExtractIconExW). Always returns null cleanly on failure so UI
    /// falls back to text labels without crashing.
    /// </summary>
    public static class DynamicIconLoader
    {
        public const uint SIID_APPLICATION = 2;
        public const uint SIID_SHIELD = 77;
        public const uint SIID_WARNING = 78;
        public const uint SIID_INFO = 79;
        public const uint SIID_ERROR = 80;

        private const uint SHGSI_ICON = 0x000000100;
        private const uint SHGSI_LARGEICON = 0x000000000;
        private const uint SHGSI_SMALLICON = 0x000000001;

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct SHSTOCKICONINFO
        {
            public uint cbSize;
            public IntPtr hIcon;
            public int iSysIconIndex;
            public int iIcon;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)]
            public string szPath;
        }

        [DllImport("shell32.dll", SetLastError = false)]
        private static extern int SHGetStockIconInfo(uint siid, uint uFlags, ref SHSTOCKICONINFO psii);

        [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = false)]
        private static extern uint ExtractIconExW(
            string lpszFile,
            int nIconIndex,
            IntPtr[] phiconLarge,
            IntPtr[] phiconSmall,
            uint nIcons);

        [DllImport("user32.dll", SetLastError = false)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool DestroyIcon(IntPtr hIcon);

        public static Icon TryLoadFromInstalledFile(string filePath, bool large = true)
        {
            if (string.IsNullOrWhiteSpace(filePath) || !File.Exists(filePath))
            {
                return null;
            }

            try
            {
                if (filePath.EndsWith(".ico", StringComparison.OrdinalIgnoreCase))
                {
                    using (var raw = new Icon(filePath, large ? 32 : 16, large ? 32 : 16))
                    {
                        return (Icon)raw.Clone();
                    }
                }

                Icon extracted = TryExtractFromModule(filePath, 0, large);
                if (extracted != null) return extracted;

                using (Icon assoc = Icon.ExtractAssociatedIcon(filePath))
                {
                    return assoc != null ? (Icon)assoc.Clone() : null;
                }
            }
            catch
            {
                return null;
            }
        }

        public static Icon TryLoadStockIcon(uint siid, bool large = true)
        {
            try
            {
                var info = new SHSTOCKICONINFO
                {
                    cbSize = (uint)Marshal.SizeOf(typeof(SHSTOCKICONINFO))
                };

                uint flags = SHGSI_ICON | (large ? SHGSI_LARGEICON : SHGSI_SMALLICON);
                int hr = SHGetStockIconInfo(siid, flags, ref info);
                if (hr == 0 && info.hIcon != IntPtr.Zero)
                {
                    try
                    {
                        using (Icon tmp = Icon.FromHandle(info.hIcon))
                        {
                            return (Icon)tmp.Clone();
                        }
                    }
                    finally
                    {
                        DestroyIcon(info.hIcon);
                    }
                }
            }
            catch { }

            // Fallback to shell32.dll standard index
            int fallbackIdx = siid == SIID_SHIELD ? 244 : (siid == SIID_ERROR ? 109 : 2);
            return TryExtractFromModule("shell32.dll", fallbackIdx, large);
        }

        public static Icon TryExtractFromModule(string modulePath, int iconIndex, bool large = true)
        {
            try
            {
                IntPtr[] largeArr = large ? new IntPtr[1] : null;
                IntPtr[] smallArr = large ? null : new IntPtr[1];
                uint count = ExtractIconExW(modulePath, iconIndex, largeArr, smallArr, 1);
                IntPtr handle = large
                    ? (largeArr != null ? largeArr[0] : IntPtr.Zero)
                    : (smallArr != null ? smallArr[0] : IntPtr.Zero);

                if (count > 0 && handle != IntPtr.Zero)
                {
                    try
                    {
                        using (Icon tmp = Icon.FromHandle(handle))
                        {
                            return (Icon)tmp.Clone();
                        }
                    }
                    finally
                    {
                        DestroyIcon(handle);
                    }
                }
            }
            catch { }
            return null;
        }
    }
}
