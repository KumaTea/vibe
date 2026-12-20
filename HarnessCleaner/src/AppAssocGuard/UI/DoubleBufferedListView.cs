using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace AppAssocGuard.UI
{
    /// <summary>
    /// Flicker-free WinForms ListView with both managed DoubleBuffered and native LVS_EX_DOUBLEBUFFER
    /// so dragging column headers or resizing rows never flashes.
    /// </summary>
    public sealed class DoubleBufferedListView : ListView
    {
        private const int LVM_FIRST = 0x1000;
        private const int LVM_SETEXTENDEDLISTVIEWSTYLE = LVM_FIRST + 54;
        private const int LVS_EX_DOUBLEBUFFER = 0x00010000;
        private const int WM_ERASEBKGND = 0x0014;

        [DllImport("user32.dll", CharSet = CharSet.Auto)]
        private static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);

        public DoubleBufferedListView()
        {
            DoubleBuffered = true;
            SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint, true);
            SetStyle(ControlStyles.EnableNotifyMessage, true);
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            try
            {
                SendMessage(Handle, LVM_SETEXTENDEDLISTVIEWSTYLE, (IntPtr)LVS_EX_DOUBLEBUFFER, (IntPtr)LVS_EX_DOUBLEBUFFER);
            }
            catch { }
        }

        protected override void OnNotifyMessage(Message m)
        {
            // Suppress redundant background erase during column-header drag and live resize
            if (m.Msg != WM_ERASEBKGND)
            {
                base.OnNotifyMessage(m);
            }
        }
    }
}
