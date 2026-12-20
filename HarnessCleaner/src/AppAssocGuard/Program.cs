using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using AppAssocGuard.Core.Native;
using AppAssocGuard.UI;

namespace AppAssocGuard
{
    internal static class Program
    {
        private const int ATTACH_PARENT_PROCESS = -1;

        [DllImport("kernel32.dll", SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool AttachConsole(int dwProcessId);

        [STAThread]
        private static int Main(string[] args)
        {
            var registry = new Win32RegistryStore();
            var fs = new WindowsFileSystem();
            var processChecker = new WindowsProcessChecker();
            var assocQuery = new ShlwapiAssociationQuery();
            var shellNotifier = new Shell32Notifier();
            var env = new WindowsEnvironmentContext(registry);
            var opLock = new MutexOperationLock();

            if (args != null && args.Length > 0)
            {
                if (!Console.IsOutputRedirected)
                {
                    AttachConsole(ATTACH_PARENT_PROCESS);
                }
                try
                {
                    Console.OutputEncoding = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);
                }
                catch { }

                return CliRunner.Run(args, registry, fs, processChecker, assocQuery, env, Console.Out, Console.Error);
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new MainForm(registry, fs, processChecker, assocQuery, shellNotifier, env, opLock));
            return 0;
        }
    }
}
