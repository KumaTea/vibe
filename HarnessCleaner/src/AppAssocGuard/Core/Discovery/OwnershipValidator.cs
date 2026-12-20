using System;
using System.IO;

namespace AppAssocGuard.Core.Discovery
{
    public static class OwnershipValidator
    {
        /// <summary>
        /// Extracts executable path from a Windows registry shell open command line without executing anything.
        /// Handles quoted paths ("D:\Apps\Doubao\app\Doubao.exe" --arg %1) and unquoted paths with .exe.
        /// </summary>
        public static string ExtractExecutableFromCommand(string commandLine)
        {
            if (string.IsNullOrWhiteSpace(commandLine)) return null;
            string s = commandLine.Trim();

            if (s.StartsWith("\"", StringComparison.Ordinal))
            {
                int closing = s.IndexOf('"', 1);
                if (closing <= 1) return null;
                return s.Substring(1, closing - 1).Trim();
            }

            // Unquoted: locate .exe boundary to handle paths containing spaces safely
            int exeIdx = s.IndexOf(".exe", StringComparison.OrdinalIgnoreCase);
            if (exeIdx > 0)
            {
                int end = exeIdx + 4;
                if (end == s.Length || char.IsWhiteSpace(s[end]))
                {
                    return s.Substring(0, end).Trim();
                }
            }

            int spaceIdx = s.IndexOf(' ');
            return spaceIdx > 0 ? s.Substring(0, spaceIdx).Trim() : s;
        }

        /// <summary>
        /// Normalizes a filesystem path for safe prefix comparison (prevents D:\Apps\WorkBuddyFake matching D:\Apps\WorkBuddy).
        /// </summary>
        public static string NormalizePath(string path)
        {
            if (string.IsNullOrWhiteSpace(path)) return null;
            string trimmed = path.Trim().Trim('"');
            if (trimmed.Length == 0) return null;
            try
            {
                // Avoid Path.GetFullPath throwing on invalid characters or env vars
                if (trimmed.IndexOf('%') >= 0) return null;
                string full = Path.GetFullPath(trimmed);
                return full.TrimEnd('\\');
            }
            catch
            {
                return null;
            }
        }

        /// <summary>
        /// Verifies that executablePath is strictly inside installRoot (or exact match) with directory boundary check.
        /// </summary>
        public static bool IsExecutableUnderInstallRoot(string executablePath, string installRoot, string expectedExeFileName)
        {
            string normExe = NormalizePath(executablePath);
            string normRoot = NormalizePath(installRoot);
            if (string.IsNullOrEmpty(normExe) || string.IsNullOrEmpty(normRoot)) return false;

            if (!string.IsNullOrEmpty(expectedExeFileName))
            {
                string fileName = Path.GetFileName(normExe);
                if (!string.Equals(fileName, expectedExeFileName, StringComparison.OrdinalIgnoreCase))
                {
                    return false;
                }
            }

            if (string.Equals(normExe, normRoot, StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }

            string rootWithSep = normRoot + "\\";
            return normExe.StartsWith(rootWithSep, StringComparison.OrdinalIgnoreCase);
        }
    }
}
