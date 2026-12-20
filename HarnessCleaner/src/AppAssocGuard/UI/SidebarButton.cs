using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Windows.Forms;

namespace AppAssocGuard.UI
{
    /// <summary>
    /// DPI-aware owner-drawn sidebar navigation button with dynamic runtime icon (or text badge fallback).
    /// Measures text metrics dynamically so 100%–250% DPI scaling never clips labels.
    /// </summary>
    public sealed class SidebarButton : Control
    {
        private bool _selected;
        private bool _hovered;
        private Icon _icon;
        private string _title = string.Empty;
        private string _subtitle = string.Empty;
        private string _fallbackGlyph = "?";
        private bool _isInstalled = true;

        public string ViewKey { get; set; }

        public bool Selected
        {
            get => _selected;
            set
            {
                if (_selected != value)
                {
                    _selected = value;
                    Invalidate();
                }
            }
        }

        public string Title
        {
            get => _title;
            set { _title = value ?? string.Empty; Invalidate(); }
        }

        public string Subtitle
        {
            get => _subtitle;
            set { _subtitle = value ?? string.Empty; Invalidate(); }
        }

        public string FallbackGlyph
        {
            get => _fallbackGlyph;
            set { _fallbackGlyph = value ?? "?"; Invalidate(); }
        }

        public bool IsInstalled
        {
            get => _isInstalled;
            set { _isInstalled = value; Invalidate(); }
        }

        public SidebarButton()
        {
            SetStyle(
                ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer |
                ControlStyles.UserPaint |
                ControlStyles.ResizeRedraw,
                true);
            Cursor = Cursors.Hand;
            Dock = DockStyle.Top;
            Font = new Font("Microsoft YaHei UI", 9.5f, FontStyle.Regular);
            Height = Scale(68);
        }

        private int Scale(int px96)
        {
            float dpi = DeviceDpi > 0 ? DeviceDpi : 96f;
            return (int)Math.Round(px96 * (dpi / 96f));
        }

        public void RefreshDpiLayout()
        {
            Height = Scale(68);
            Invalidate();
        }

        public void SetDynamicIcon(Icon newIcon)
        {
            Icon old = _icon;
            _icon = newIcon;
            old?.Dispose();
            Invalidate();
        }

        protected override void OnMouseEnter(EventArgs e)
        {
            base.OnMouseEnter(e);
            _hovered = true;
            Invalidate();
        }

        protected override void OnMouseLeave(EventArgs e)
        {
            base.OnMouseLeave(e);
            _hovered = false;
            Invalidate();
        }

        protected override void OnPaint(PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.HighQuality;
            g.InterpolationMode = InterpolationMode.HighQualityBicubic;

            Color bg = _selected
                ? Color.FromArgb(232, 241, 254)
                : (_hovered ? Color.FromArgb(241, 244, 249) : Color.FromArgb(248, 249, 251));

            using (var bgBrush = new SolidBrush(bg))
            {
                g.FillRectangle(bgBrush, ClientRectangle);
            }

            if (_selected)
            {
                using (var accent = new SolidBrush(Color.FromArgb(15, 98, 254)))
                {
                    g.FillRectangle(accent, 0, Scale(8), Scale(4), Math.Max(4, Height - Scale(16)));
                }
            }

            int iconSize = Scale(32);
            int iconX = Scale(14);
            int iconY = (Height - iconSize) / 2;

            if (_icon != null)
            {
                try
                {
                    g.DrawIcon(_icon, new Rectangle(iconX, iconY, iconSize, iconSize));
                }
                catch
                {
                    DrawFallbackBadge(g, iconX, iconY, iconSize);
                }
            }
            else
            {
                DrawFallbackBadge(g, iconX, iconY, iconSize);
            }

            int textX = iconX + iconSize + Scale(10);
            int textWidth = Math.Max(10, Width - textX - Scale(8));

            Color titleColor = _selected
                ? Color.FromArgb(15, 68, 178)
                : (_isInstalled ? Color.FromArgb(30, 35, 45) : Color.FromArgb(110, 118, 129));
            Color subColor = _isInstalled ? Color.FromArgb(95, 105, 120) : Color.FromArgb(165, 95, 40);

            using (var titleFont = new Font(Font.FontFamily, 9.75f, _selected ? FontStyle.Bold : FontStyle.Regular))
            using (var subFont = new Font(Font.FontFamily, 8.25f, FontStyle.Regular))
            {
                const TextFormatFlags flags = TextFormatFlags.Left | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix | TextFormatFlags.SingleLine;
                Size titleSz = TextRenderer.MeasureText(g, string.IsNullOrEmpty(_title) ? "A" : _title, titleFont, new Size(textWidth, Height), flags);
                Size subSz = TextRenderer.MeasureText(g, string.IsNullOrEmpty(_subtitle) ? "A" : _subtitle, subFont, new Size(textWidth, Height), flags);

                int gap = Scale(3);
                int totalTextH = titleSz.Height + gap + subSz.Height;
                int startY = Math.Max(Scale(4), (Height - totalTextH) / 2);

                TextRenderer.DrawText(
                    g,
                    _title,
                    titleFont,
                    new Rectangle(textX, startY, textWidth, titleSz.Height + 2),
                    titleColor,
                    flags);

                TextRenderer.DrawText(
                    g,
                    _subtitle,
                    subFont,
                    new Rectangle(textX, startY + titleSz.Height + gap, textWidth, subSz.Height + 2),
                    subColor,
                    flags);
            }

            using (var sep = new Pen(Color.FromArgb(232, 236, 241)))
            {
                g.DrawLine(sep, Scale(12), Height - 1, Width - Scale(12), Height - 1);
            }
        }

        private void DrawFallbackBadge(Graphics g, int x, int y, int size)
        {
            Color badgeColor = _selected
                ? Color.FromArgb(15, 98, 254)
                : (_isInstalled ? Color.FromArgb(95, 110, 130) : Color.FromArgb(175, 182, 192));

            using (var b = new SolidBrush(badgeColor))
            {
                g.FillEllipse(b, x, y, size, size);
            }
            using (var glyphFont = new Font(Font.FontFamily, 11f, FontStyle.Bold))
            {
                TextRenderer.DrawText(
                    g,
                    _fallbackGlyph,
                    glyphFont,
                    new Rectangle(x, y, size, size),
                    Color.White,
                    TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
            }
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing)
            {
                _icon?.Dispose();
                _icon = null;
            }
            base.Dispose(disposing);
        }
    }
}
