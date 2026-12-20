using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using System.Windows.Forms;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Discovery;
using AppAssocGuard.Core.Execution;
using AppAssocGuard.Core.Journal;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Native;
using AppAssocGuard.Core.Planning;
using AppAssocGuard.Core.Rules;

namespace AppAssocGuard.UI
{
    public sealed class MainForm : Form
    {
        private readonly IRegistryStore _registry;
        private readonly IFileSystem _fs;
        private readonly IProcessChecker _processChecker;
        private readonly IAssociationQuery _assocQuery;
        private readonly IShellNotifier _shellNotifier;
        private readonly IEnvironmentContext _env;
        private readonly IOperationLock _opLock;
        private readonly AssociationGraphBuilder _graphBuilder;
        private readonly CleanupPlanner _planner;
        private readonly JsonJournalStore _journalStore;
        private readonly TransactionalExecutor _executor;
        private readonly UpdateControlService _updateControl;

        private float _dpiScale = 1f;
        private ScanSnapshot _snapshot;
        private CleanupPlan _currentPlan;
        private string _activeView = ProductIds.All;
        private readonly HashSet<string> _checkedRouteIds = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        private bool _suppressItemCheckedEvent;

        // Sidebar
        private Panel _sidebarPanel;
        private SidebarButton _btnAll;
        private SidebarButton _btnWorkBuddy;
        private SidebarButton _btnDoubao;

        // Top summary
        private Label _lblViewTitle;
        private Label _lblSummaryBanner;
        private FlowLayoutPanel _groupQuickBar;

        // Tabs
        private TabControl _tabs;
        private DoubleBufferedListView _lvRoutes;
        private Label _lblPlanHeader;
        private TextBox _txtResidualBanner;
        private DoubleBufferedListView _lvPreviewOps;
        private DoubleBufferedListView _lvDiagnostics;
        private TextBox _txtMarkerDetails;

        // Journal tab
        private TextBox _txtBackupDir;
        private DoubleBufferedListView _lvJournals;
        private TextBox _txtJournalDetail;

        // Update Control tab (optional, independent from association cleanup)
        private Label _lblWbUpdateStatus;
        private Label _lblWbUpdateDetail;
        private Button _btnDisableWbUpdate;
        private Button _btnRestoreWbUpdate;
        private Label _lblDbUpdateStatus;
        private Label _lblDbUpdateDetail;
        private Button _btnDisableDbUpdate;
        private Button _btnRestoreDbUpdate;

        // Bottom bar
        private Label _lblBottomStatus;
        private Button _btnRescan;
        private Button _btnExportReport;
        private Button _btnExecute;

        public MainForm(
            IRegistryStore registry,
            IFileSystem fs,
            IProcessChecker processChecker,
            IAssociationQuery assocQuery,
            IShellNotifier shellNotifier,
            IEnvironmentContext env,
            IOperationLock opLock)
        {
            _registry = registry;
            _fs = fs;
            _processChecker = processChecker;
            _assocQuery = assocQuery;
            _shellNotifier = shellNotifier;
            _env = env;
            _opLock = opLock;

            _graphBuilder = new AssociationGraphBuilder(_registry, _fs, _processChecker, _assocQuery, _env);
            _planner = new CleanupPlanner();
            _journalStore = new JsonJournalStore(_fs);
            _executor = new TransactionalExecutor(_registry, _fs, _processChecker, _assocQuery, _shellNotifier, _env, _opLock);
            _updateControl = new UpdateControlService(_registry, _fs, _shellNotifier, _env);

            DetectDpiScale();
            InitializeLayout();
            LoadWindowIcon();
        }

        private void DetectDpiScale()
        {
            try
            {
                if (DeviceDpi > 0)
                {
                    _dpiScale = DeviceDpi / 96f;
                    return;
                }
                using (Graphics g = CreateGraphics())
                {
                    _dpiScale = g.DpiX / 96f;
                }
            }
            catch
            {
                _dpiScale = 1f;
            }
        }

        private int S(int px96) => (int)Math.Round(px96 * _dpiScale);

        private Padding SPad(int left, int top, int right, int bottom) =>
            new Padding(S(left), S(top), S(right), S(bottom));

        private void LoadWindowIcon()
        {
            // Load the compact embedded broom icon from the executable itself (with system shield fallback)
            try
            {
                Icon appIcon = DynamicIconLoader.TryLoadFromInstalledFile(Application.ExecutablePath, large: false);
                if (appIcon != null)
                {
                    Icon = appIcon;
                    return;
                }
            }
            catch { }

            Icon stock = DynamicIconLoader.TryLoadStockIcon(DynamicIconLoader.SIID_SHIELD, large: false);
            if (stock != null) Icon = stock;
        }

        private void InitializeLayout()
        {
            SuspendLayout();

            Text = Strings.MainWindowTitle;
            Font = new Font("Microsoft YaHei UI", 9f);
            BackColor = Color.White;
            StartPosition = FormStartPosition.CenterScreen;

            Rectangle workArea = Screen.FromControl(this).WorkingArea;
            int targetW = Math.Min(S(1180), Math.Max(S(820), workArea.Width - S(48)));
            int targetH = Math.Min(S(760), Math.Max(S(560), workArea.Height - S(48)));
            Size = new Size(targetW, targetH);
            MinimumSize = new Size(
                Math.Min(S(900), workArea.Width - S(24)),
                Math.Min(S(580), workArea.Height - S(24)));

            // ==================== Left Icon Sidebar (3 fixed entries) ====================
            _sidebarPanel = new Panel
            {
                Dock = DockStyle.Left,
                Width = S(204),
                BackColor = Color.FromArgb(248, 249, 251),
                Padding = new Padding(0, 0, 1, 0)
            };
            _sidebarPanel.Paint += (s, e) =>
            {
                using (var pen = new Pen(Color.FromArgb(224, 228, 234)))
                {
                    e.Graphics.DrawLine(pen, _sidebarPanel.Width - 1, 0, _sidebarPanel.Width - 1, _sidebarPanel.Height);
                }
            };

            var brandPanel = new Panel
            {
                Dock = DockStyle.Top,
                Height = S(64),
                BackColor = Color.FromArgb(241, 244, 249),
                Padding = SPad(14, 10, 10, 8)
            };
            var lblBrandTitle = new Label
            {
                Dock = DockStyle.Top,
                AutoSize = true,
                Text = Strings.SidebarBrandTitle,
                Font = new Font("Microsoft YaHei UI", 10.5f, FontStyle.Bold),
                ForeColor = Color.FromArgb(20, 34, 58)
            };
            var lblBrandSub = new Label
            {
                Dock = DockStyle.Top,
                AutoSize = true,
                Padding = SPad(0, 2, 0, 0),
                Text = Strings.SidebarBrandSubtitle,
                Font = new Font("Microsoft YaHei UI", 8f),
                ForeColor = Color.FromArgb(90, 102, 120)
            };
            brandPanel.Controls.Add(lblBrandSub);
            brandPanel.Controls.Add(lblBrandTitle);

            _btnDoubao = new SidebarButton
            {
                ViewKey = ProductIds.Doubao,
                Title = Strings.NavDoubaoTitle,
                Subtitle = Strings.NavScanningSubtitle,
                FallbackGlyph = Strings.NavDoubaoGlyph
            };
            _btnDoubao.Click += (s, e) => SwitchView(ProductIds.Doubao);

            _btnWorkBuddy = new SidebarButton
            {
                ViewKey = ProductIds.WorkBuddy,
                Title = Strings.NavWorkBuddyTitle,
                Subtitle = Strings.NavScanningSubtitle,
                FallbackGlyph = Strings.NavWorkBuddyGlyph
            };
            _btnWorkBuddy.Click += (s, e) => SwitchView(ProductIds.WorkBuddy);

            _btnAll = new SidebarButton
            {
                ViewKey = ProductIds.All,
                Title = Strings.NavAllTitle,
                Subtitle = Strings.NavScanningSubtitle,
                FallbackGlyph = Strings.NavAllGlyph,
                Selected = true
            };
            _btnAll.Click += (s, e) => SwitchView(ProductIds.All);

            var lblSidebarFooter = new Label
            {
                Dock = DockStyle.Bottom,
                AutoSize = false,
                Height = S(96),
                Padding = SPad(14, 8, 12, 10),
                Font = new Font("Microsoft YaHei UI", 8f),
                ForeColor = Color.FromArgb(100, 112, 128),
                Text = Strings.SidebarFooter
            };

            _sidebarPanel.Controls.Add(_btnDoubao);
            _sidebarPanel.Controls.Add(_btnWorkBuddy);
            _sidebarPanel.Controls.Add(_btnAll);
            _sidebarPanel.Controls.Add(brandPanel);
            _sidebarPanel.Controls.Add(lblSidebarFooter);

            // ==================== Bottom Action Bar ====================
            var bottomBar = new Panel
            {
                Dock = DockStyle.Bottom,
                Height = S(58),
                BackColor = Color.FromArgb(246, 248, 250),
                Padding = SPad(14, 10, 14, 10)
            };
            bottomBar.Paint += (s, e) =>
            {
                using (var pen = new Pen(Color.FromArgb(224, 228, 234)))
                {
                    e.Graphics.DrawLine(pen, 0, 0, bottomBar.Width, 0);
                }
            };

            _lblBottomStatus = new Label
            {
                Dock = DockStyle.Fill,
                TextAlign = ContentAlignment.MiddleLeft,
                AutoEllipsis = true,
                ForeColor = Color.FromArgb(55, 65, 81),
                Text = Strings.BottomScanning
            };

            var btnFlow = new FlowLayoutPanel
            {
                Dock = DockStyle.Right,
                AutoSize = true,
                WrapContents = false,
                FlowDirection = FlowDirection.LeftToRight,
                Margin = new Padding(0)
            };

            _btnRescan = CreateActionButton(Strings.BtnRescan, false);
            _btnRescan.Click += (s, e) => RunReadOnlyScan(resetSelectionToRecommended: false);

            _btnExportReport = CreateActionButton(Strings.BtnExportReport, false);
            _btnExportReport.Click += (s, e) => ExportRedactedReport();

            _btnExecute = CreateActionButton(Strings.BtnExecuteClean, true);
            _btnExecute.Click += (s, e) => ExecuteCurrentPlan();

            btnFlow.Controls.Add(_btnRescan);
            btnFlow.Controls.Add(_btnExportReport);
            btnFlow.Controls.Add(_btnExecute);
            bottomBar.Controls.Add(_lblBottomStatus);
            bottomBar.Controls.Add(btnFlow);

            // ==================== Main Right Container ====================
            var mainPanel = new Panel
            {
                Dock = DockStyle.Fill,
                Padding = SPad(14, 12, 14, 8),
                BackColor = Color.White
            };

            // DPI-safe AutoSize Header TableLayoutPanel (never clips at 200% DPI!)
            var headerPanel = new TableLayoutPanel
            {
                Dock = DockStyle.Top,
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                ColumnCount = 2,
                RowCount = 2,
                BackColor = Color.FromArgb(248, 250, 253),
                Padding = SPad(12, 10, 12, 10),
                Margin = new Padding(0)
            };
            headerPanel.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f));
            headerPanel.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            headerPanel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            headerPanel.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            headerPanel.Paint += (s, e) =>
            {
                using (var pen = new Pen(Color.FromArgb(222, 230, 240)))
                {
                    e.Graphics.DrawRectangle(pen, 0, 0, headerPanel.Width - 1, headerPanel.Height - 1);
                }
            };

            _lblViewTitle = new Label
            {
                Dock = DockStyle.Fill,
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 11f, FontStyle.Bold),
                ForeColor = Color.FromArgb(20, 32, 52),
                Text = Strings.ViewTitleAll,
                Margin = new Padding(0, 0, S(8), S(4))
            };

            var btnDefaultApps = new Button
            {
                Text = Strings.BtnOpenDefaultApps,
                AutoSize = true,
                FlatStyle = FlatStyle.System,
                Padding = SPad(8, 2, 8, 2),
                Margin = new Padding(0, 0, 0, S(4)),
                Anchor = AnchorStyles.Right | AnchorStyles.Top
            };
            btnDefaultApps.Click += (s, e) => OpenDefaultAppsSettings();

            _lblSummaryBanner = new Label
            {
                Dock = DockStyle.Fill,
                AutoSize = true,
                ForeColor = Color.FromArgb(62, 74, 92),
                Text = Strings.InitialSummaryBanner,
                Margin = new Padding(0, S(2), 0, 0)
            };

            headerPanel.Controls.Add(_lblViewTitle, 0, 0);
            headerPanel.Controls.Add(btnDefaultApps, 1, 0);
            headerPanel.Controls.Add(_lblSummaryBanner, 0, 1);
            headerPanel.SetColumnSpan(_lblSummaryBanner, 2);

            // Tabs
            _tabs = new TabControl
            {
                Dock = DockStyle.Fill,
                Padding = new Point(S(10), S(5))
            };

            _tabs.TabPages.Add(BuildRoutesTab());
            _tabs.TabPages.Add(BuildPreviewTab());
            _tabs.TabPages.Add(BuildDiagnosticsTab());
            _tabs.TabPages.Add(BuildJournalTab());
            _tabs.TabPages.Add(BuildUpdateControlTab());

            var spacer = new Panel { Dock = DockStyle.Top, Height = S(8) };
            mainPanel.Controls.Add(_tabs);
            mainPanel.Controls.Add(spacer);
            mainPanel.Controls.Add(headerPanel);

            Controls.Add(mainPanel);
            Controls.Add(bottomBar);
            Controls.Add(_sidebarPanel);

            ResumeLayout(performLayout: true);

            Load += (s, e) =>
            {
                _btnAll.RefreshDpiLayout();
                _btnWorkBuddy.RefreshDpiLayout();
                _btnDoubao.RefreshDpiLayout();
                RunReadOnlyScan(resetSelectionToRecommended: true);
            };
        }

        private TabPage BuildRoutesTab()
        {
            var page = new TabPage(Strings.TabRoutes) { Padding = SPad(8, 8, 8, 8), BackColor = Color.White };

            _groupQuickBar = new FlowLayoutPanel
            {
                Dock = DockStyle.Top,
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                WrapContents = true,
                FlowDirection = FlowDirection.LeftToRight,
                Padding = SPad(0, 0, 0, 6)
            };

            _lvRoutes = new DoubleBufferedListView
            {
                Dock = DockStyle.Fill,
                View = View.Details,
                CheckBoxes = true,
                FullRowSelect = true,
                GridLines = true,
                HideSelection = false
            };
            _lvRoutes.Columns.Add(Strings.ColAppCheck, S(115));
            _lvRoutes.Columns.Add(Strings.ColGroup, S(215));
            _lvRoutes.Columns.Add(Strings.ColExtension, S(70));
            _lvRoutes.Columns.Add(Strings.ColProgId, S(225));
            _lvRoutes.Columns.Add(Strings.ColSlotCount, S(54));
            _lvRoutes.Columns.Add(Strings.ColEffectiveDefault, S(165));
            _lvRoutes.Columns.Add(Strings.ColStatusNotes, S(290));

            _lvRoutes.ItemCheck += LvRoutes_ItemCheck;
            _lvRoutes.ItemChecked += LvRoutes_ItemChecked;

            page.Controls.Add(_lvRoutes);
            page.Controls.Add(_groupQuickBar);
            return page;
        }

        private TabPage BuildPreviewTab()
        {
            var page = new TabPage(Strings.TabPreview) { Padding = SPad(8, 8, 8, 8), BackColor = Color.White };

            _lblPlanHeader = new Label
            {
                Dock = DockStyle.Top,
                AutoSize = true,
                Padding = SPad(0, 2, 0, 6),
                Font = new Font("Microsoft YaHei UI", 9.25f, FontStyle.Bold),
                ForeColor = Color.FromArgb(25, 55, 110),
                Text = Strings.PreviewHeaderEmpty
            };

            _txtResidualBanner = new TextBox
            {
                Dock = DockStyle.Top,
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                Height = S(78),
                BackColor = Color.FromArgb(255, 250, 235),
                ForeColor = Color.FromArgb(120, 70, 10),
                BorderStyle = BorderStyle.FixedSingle
            };

            _lvPreviewOps = new DoubleBufferedListView
            {
                Dock = DockStyle.Fill,
                View = View.Details,
                FullRowSelect = true,
                GridLines = true
            };
            _lvPreviewOps.Columns.Add(Strings.ColSeq, S(68));
            _lvPreviewOps.Columns.Add(Strings.ColAction, S(92));
            _lvPreviewOps.Columns.Add(Strings.ColHiveView, S(118));
            _lvPreviewOps.Columns.Add(Strings.ColSubKey, S(360));
            _lvPreviewOps.Columns.Add(Strings.ColValueName, S(175));
            _lvPreviewOps.Columns.Add(Strings.ColValueKind, S(82));
            _lvPreviewOps.Columns.Add(Strings.ColCurrentData, S(150));

            var gap = new Panel { Dock = DockStyle.Top, Height = S(6) };
            page.Controls.Add(_lvPreviewOps);
            page.Controls.Add(gap);
            page.Controls.Add(_txtResidualBanner);
            page.Controls.Add(_lblPlanHeader);
            return page;
        }

        private TabPage BuildDiagnosticsTab()
        {
            var page = new TabPage(Strings.TabDiagnostics) { Padding = SPad(8, 8, 8, 8), BackColor = Color.White };

            _txtMarkerDetails = new TextBox
            {
                Dock = DockStyle.Top,
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Vertical,
                Height = S(116),
                BackColor = Color.FromArgb(247, 249, 252),
                BorderStyle = BorderStyle.FixedSingle,
                Font = new Font("Consolas", 9f)
            };

            _lvDiagnostics = new DoubleBufferedListView
            {
                Dock = DockStyle.Fill,
                View = View.Details,
                FullRowSelect = true,
                GridLines = true
            };
            _lvDiagnostics.Columns.Add(Strings.ColDiagCategory, S(115));
            _lvDiagnostics.Columns.Add(Strings.ColDiagProduct, S(90));
            _lvDiagnostics.Columns.Add(Strings.ColDiagSeverity, S(80));
            _lvDiagnostics.Columns.Add(Strings.ColDiagTitle, S(260));
            _lvDiagnostics.Columns.Add(Strings.ColDiagLocation, S(240));
            _lvDiagnostics.Columns.Add(Strings.ColDiagDetail, S(320));

            var gap = new Panel { Dock = DockStyle.Top, Height = S(6) };
            page.Controls.Add(_lvDiagnostics);
            page.Controls.Add(gap);
            page.Controls.Add(_txtMarkerDetails);
            return page;
        }

        private TabPage BuildJournalTab()
        {
            var page = new TabPage(Strings.TabJournal) { Padding = SPad(8, 8, 8, 8), BackColor = Color.White };

            var topBar = new TableLayoutPanel
            {
                Dock = DockStyle.Top,
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                ColumnCount = 5,
                RowCount = 1,
                Padding = SPad(0, 0, 0, 6)
            };
            topBar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            topBar.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f));
            topBar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            topBar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            topBar.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));

            var lblDir = new Label
            {
                Text = Strings.LabelBackupDir,
                AutoSize = true,
                Anchor = AnchorStyles.Left,
                Margin = new Padding(0, S(5), S(6), 0)
            };
            _txtBackupDir = new TextBox
            {
                Dock = DockStyle.Fill,
                Text = _journalStore.GetDefaultJournalDirectory(_env),
                Margin = new Padding(0, S(2), S(6), 0)
            };

            var btnBrowse = new Button { Text = Strings.BtnBrowseDir, AutoSize = true, Padding = SPad(6, 2, 6, 2), Margin = new Padding(0, 0, S(6), 0) };
            btnBrowse.Click += (s, e) => BrowseBackupDirectory();

            var btnRefreshJournals = new Button { Text = Strings.BtnRefreshJournals, AutoSize = true, Padding = SPad(6, 2, 6, 2), Margin = new Padding(0, 0, S(6), 0) };
            btnRefreshJournals.Click += (s, e) => RefreshJournalList();

            var btnRollback = new Button { Text = Strings.BtnRollbackSelected, AutoSize = true, Padding = SPad(8, 2, 8, 2), Margin = new Padding(0) };
            btnRollback.Click += (s, e) => RollbackSelectedJournal();

            topBar.Controls.Add(lblDir, 0, 0);
            topBar.Controls.Add(_txtBackupDir, 1, 0);
            topBar.Controls.Add(btnBrowse, 2, 0);
            topBar.Controls.Add(btnRefreshJournals, 3, 0);
            topBar.Controls.Add(btnRollback, 4, 0);

            var split = new SplitContainer
            {
                Dock = DockStyle.Fill,
                Orientation = Orientation.Horizontal,
                SplitterDistance = S(220)
            };

            _lvJournals = new DoubleBufferedListView
            {
                Dock = DockStyle.Fill,
                View = View.Details,
                FullRowSelect = true,
                GridLines = true,
                MultiSelect = false
            };
            _lvJournals.Columns.Add(Strings.ColJournalFile, S(260));
            _lvJournals.Columns.Add(Strings.ColJournalTime, S(170));
            _lvJournals.Columns.Add(Strings.ColJournalStatus, S(150));
            _lvJournals.Columns.Add(Strings.ColJournalCount, S(65));
            _lvJournals.Columns.Add(Strings.ColJournalPlanId, S(175));
            _lvJournals.SelectedIndexChanged += (s, e) => ShowSelectedJournalDetail();

            _txtJournalDetail = new TextBox
            {
                Dock = DockStyle.Fill,
                Multiline = true,
                ReadOnly = true,
                ScrollBars = ScrollBars.Both,
                WordWrap = false,
                Font = new Font("Consolas", 8.75f),
                BackColor = Color.FromArgb(248, 249, 251)
            };

            split.Panel1.Controls.Add(_lvJournals);
            split.Panel2.Controls.Add(_txtJournalDetail);

            page.Controls.Add(split);
            page.Controls.Add(topBar);
            return page;
        }

        private TabPage BuildUpdateControlTab()
        {
            var page = new TabPage(Strings.TabUpdateControl)
            {
                Padding = SPad(12, 12, 12, 12),
                BackColor = Color.White,
                AutoScroll = true
            };

            var root = new TableLayoutPanel
            {
                Dock = DockStyle.Top,
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                ColumnCount = 1,
                RowCount = 3
            };
            root.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f));

            var lblIntro = new Label
            {
                Dock = DockStyle.Fill,
                AutoSize = true,
                Padding = SPad(10, 8, 10, 8),
                BackColor = Color.FromArgb(255, 250, 236),
                ForeColor = Color.FromArgb(115, 70, 10),
                Text = Strings.UpdateControlIntro,
                Margin = new Padding(0, 0, 0, S(12))
            };

            // Card 1: WorkBuddy
            var wbCard = BuildUpdateProductCard(
                Strings.UpdateWbCardTitle,
                Strings.UpdateWbMechanism,
                Strings.BtnDisableWbUpdate,
                Strings.BtnRestoreWbUpdate,
                out _lblWbUpdateStatus,
                out _lblWbUpdateDetail,
                out _btnDisableWbUpdate,
                out _btnRestoreWbUpdate,
                () => RunUpdateControlAction("确认禁用 WorkBuddy 自动更新？\r\n" + Strings.UpdateWbMechanism, () => _updateControl.DisableWorkBuddyAutoUpdate()),
                () => RunUpdateControlAction("确认恢复 WorkBuddy 默认自动更新？", () => _updateControl.RestoreWorkBuddyAutoUpdate()));

            // Card 2: Doubao
            var dbCard = BuildUpdateProductCard(
                Strings.UpdateDbCardTitle,
                Strings.UpdateDbMechanism,
                Strings.BtnDisableDbUpdate,
                Strings.BtnRestoreDbUpdate,
                out _lblDbUpdateStatus,
                out _lblDbUpdateDetail,
                out _btnDisableDbUpdate,
                out _btnRestoreDbUpdate,
                () => RunUpdateControlAction("确认禁用豆包自动更新？\r\n" + Strings.UpdateDbMechanism, () => _updateControl.DisableDoubaoAutoUpdate()),
                () => RunUpdateControlAction("确认恢复豆包默认自动更新？", () => _updateControl.RestoreDoubaoAutoUpdate()));

            root.Controls.Add(lblIntro, 0, 0);
            root.Controls.Add(wbCard, 0, 1);
            root.Controls.Add(dbCard, 0, 2);

            page.Controls.Add(root);
            return page;
        }

        private Panel BuildUpdateProductCard(
            string title,
            string mechanism,
            string disableBtnText,
            string restoreBtnText,
            out Label lblStatus,
            out Label lblDetail,
            out Button btnDisable,
            out Button btnRestore,
            Action onDisable,
            Action onRestore)
        {
            var card = new TableLayoutPanel
            {
                Dock = DockStyle.Fill,
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink,
                ColumnCount = 1,
                RowCount = 5,
                BackColor = Color.FromArgb(248, 250, 253),
                Padding = SPad(14, 12, 14, 12),
                Margin = new Padding(0, 0, 0, S(12))
            };
            card.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f));
            card.Paint += (s, e) =>
            {
                using (var pen = new Pen(Color.FromArgb(220, 228, 238)))
                {
                    e.Graphics.DrawRectangle(pen, 0, 0, card.Width - 1, card.Height - 1);
                }
            };

            var lblTitle = new Label
            {
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 10.25f, FontStyle.Bold),
                ForeColor = Color.FromArgb(20, 34, 58),
                Text = title,
                Margin = new Padding(0, 0, 0, S(4))
            };

            lblStatus = new Label
            {
                AutoSize = true,
                Font = new Font("Microsoft YaHei UI", 9.25f, FontStyle.Bold),
                ForeColor = Color.FromArgb(20, 105, 65),
                Text = Strings.UpdateStatusEnabled,
                Margin = new Padding(0, 0, 0, S(4))
            };

            lblDetail = new Label
            {
                AutoSize = true,
                ForeColor = Color.FromArgb(70, 82, 98),
                Text = string.Empty,
                Margin = new Padding(0, 0, 0, S(6))
            };

            var lblMech = new Label
            {
                AutoSize = true,
                ForeColor = Color.FromArgb(88, 98, 114),
                Text = mechanism,
                Margin = new Padding(0, 0, 0, S(10))
            };

            var btnRow = new FlowLayoutPanel
            {
                AutoSize = true,
                WrapContents = true,
                FlowDirection = FlowDirection.LeftToRight,
                Margin = new Padding(0)
            };

            btnDisable = CreateActionButton(disableBtnText, false);
            btnDisable.Margin = new Padding(0, 0, S(10), 0);
            btnDisable.Click += (s, e) => onDisable();

            btnRestore = CreateActionButton(restoreBtnText, false);
            btnRestore.Margin = new Padding(0);
            btnRestore.Click += (s, e) => onRestore();

            btnRow.Controls.Add(btnDisable);
            btnRow.Controls.Add(btnRestore);

            card.Controls.Add(lblTitle, 0, 0);
            card.Controls.Add(lblStatus, 0, 1);
            card.Controls.Add(lblDetail, 0, 2);
            card.Controls.Add(lblMech, 0, 3);
            card.Controls.Add(btnRow, 0, 4);

            return card;
        }

        private void RunUpdateControlAction(string confirmText, Func<string> action)
        {
            if (MessageBox.Show(this, confirmText, Strings.DialogUpdateControlTitle, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
            {
                return;
            }
            try
            {
                string msg = action();
                RefreshUpdateControlPanel();
                MessageBox.Show(this, msg, Strings.DialogUpdateControlTitle, MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "操作失败：\r\n" + ex.Message, Strings.DialogUpdateControlTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        private void RefreshUpdateControlPanel()
        {
            UpdateControlStatus st = _updateControl.InspectStatus();

            ApplyUpdateStateVisual(_lblWbUpdateStatus, _lblWbUpdateDetail, st.WorkBuddyState, st.WorkBuddyDetail);
            _btnDisableWbUpdate.Enabled = st.WorkBuddyState != UpdateBlockState.Disabled;
            _btnRestoreWbUpdate.Enabled = st.WorkBuddyState != UpdateBlockState.DefaultEnabled;

            ApplyUpdateStateVisual(_lblDbUpdateStatus, _lblDbUpdateDetail, st.DoubaoState, st.DoubaoDetail);
            _btnDisableDbUpdate.Enabled = st.DoubaoState != UpdateBlockState.Disabled;
            _btnRestoreDbUpdate.Enabled = st.DoubaoState != UpdateBlockState.DefaultEnabled;
        }

        private static void ApplyUpdateStateVisual(Label lblStatus, Label lblDetail, UpdateBlockState state, string detail)
        {
            if (state == UpdateBlockState.Disabled)
            {
                lblStatus.Text = Strings.UpdateStatusBlocked;
                lblStatus.ForeColor = Color.FromArgb(180, 65, 20);
            }
            else if (state == UpdateBlockState.PartiallyDisabled)
            {
                lblStatus.Text = Strings.UpdateStatusPartial;
                lblStatus.ForeColor = Color.FromArgb(170, 105, 0);
            }
            else
            {
                lblStatus.Text = Strings.UpdateStatusEnabled;
                lblStatus.ForeColor = Color.FromArgb(20, 110, 65);
            }
            lblDetail.Text = detail ?? string.Empty;
        }

        private void RunReadOnlyScan(bool resetSelectionToRecommended)
        {
            Cursor = Cursors.WaitCursor;
            try
            {
                _snapshot = _graphBuilder.Scan();

                if (resetSelectionToRecommended)
                {
                    _checkedRouteIds.Clear();
                    foreach (string id in CleanupPlanner.GetDefaultRecommendedRouteIds(_snapshot, ProductIds.All))
                    {
                        _checkedRouteIds.Add(id);
                    }
                }
                else
                {
                    var validIds = new HashSet<string>(_snapshot.Routes.Select(r => r.RouteId), StringComparer.OrdinalIgnoreCase);
                    _checkedRouteIds.RemoveWhere(id => !validIds.Contains(id));
                }

                RefreshSidebarIconsAndBadges();
                RenderActiveView();
                RefreshJournalList();
                RefreshUpdateControlPanel();
            }
            catch (Exception ex)
            {
                MessageBox.Show(this, "只读扫描发生异常：\r\n" + ex.Message, Strings.DialogScanErrorTitle, MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
            finally
            {
                Cursor = Cursors.Default;
            }
        }

        private void RefreshSidebarIconsAndBadges()
        {
            if (_snapshot == null) return;

            int wbRoutes = _snapshot.Routes.Count(r => r.ProductId == ProductIds.WorkBuddy);
            int dbRoutes = _snapshot.Routes.Count(r => r.ProductId == ProductIds.Doubao);
            int totalRoutes = _snapshot.Routes.Count;

            _btnAll.Subtitle = string.Format(Strings.NavAllSubtitleFormat, totalRoutes);
            _btnAll.IsInstalled = true;
            _btnAll.SetDynamicIcon(
                DynamicIconLoader.TryLoadFromInstalledFile(Application.ExecutablePath, large: true) ??
                DynamicIconLoader.TryLoadStockIcon(DynamicIconLoader.SIID_SHIELD, large: true) ??
                DynamicIconLoader.TryLoadStockIcon(DynamicIconLoader.SIID_APPLICATION, large: true));

            _snapshot.Products.TryGetValue(ProductIds.WorkBuddy, out ProductInstallInfo wb);
            bool wbInstalled = wb != null && wb.IsInstalled;
            _btnWorkBuddy.IsInstalled = wbInstalled;
            _btnWorkBuddy.Subtitle = wbInstalled
                ? string.Format(Strings.NavInstalledFormat, wb.ActiveVersion ?? Strings.StatusInstalledDefault, wbRoutes)
                : string.Format(Strings.NavNotInstalledFormat, wbRoutes);
            _btnWorkBuddy.SetDynamicIcon(wbInstalled
                ? DynamicIconLoader.TryLoadFromInstalledFile(wb.IconSourcePath, large: true)
                : DynamicIconLoader.TryLoadStockIcon(DynamicIconLoader.SIID_INFO, large: true));

            _snapshot.Products.TryGetValue(ProductIds.Doubao, out ProductInstallInfo db);
            bool dbInstalled = db != null && db.IsInstalled;
            _btnDoubao.IsInstalled = dbInstalled;
            _btnDoubao.Subtitle = dbInstalled
                ? string.Format(Strings.NavInstalledFormat, db.ActiveVersion ?? Strings.StatusInstalledDefault, dbRoutes)
                : string.Format(Strings.NavNotInstalledFormat, dbRoutes);
            _btnDoubao.SetDynamicIcon(dbInstalled
                ? LoadDoubaoDynamicIcon(db)
                : DynamicIconLoader.TryLoadStockIcon(DynamicIconLoader.SIID_INFO, large: true));
        }

        private static Icon LoadDoubaoDynamicIcon(ProductInstallInfo db)
        {
            if (db == null) return null;
            Icon icon = DynamicIconLoader.TryLoadFromInstalledFile(db.IconSourcePath, large: true);
            if (icon != null) return icon;

            if (!string.IsNullOrEmpty(db.ExecutablePath))
            {
                string dir = Path.GetDirectoryName(db.ExecutablePath);
                if (!string.IsNullOrEmpty(dir))
                {
                    icon = DynamicIconLoader.TryLoadFromInstalledFile(Path.Combine(dir, "icon.ico"), large: true);
                    if (icon != null) return icon;
                }
            }
            if (!string.IsNullOrEmpty(db.InstallRoot))
            {
                icon = DynamicIconLoader.TryLoadFromInstalledFile(Path.Combine(db.InstallRoot, "icon.ico"), large: true);
                if (icon != null) return icon;
            }
            return null;
        }

        private void SwitchView(string viewKey)
        {
            _activeView = viewKey;
            _btnAll.Selected = string.Equals(viewKey, ProductIds.All, StringComparison.OrdinalIgnoreCase);
            _btnWorkBuddy.Selected = string.Equals(viewKey, ProductIds.WorkBuddy, StringComparison.OrdinalIgnoreCase);
            _btnDoubao.Selected = string.Equals(viewKey, ProductIds.Doubao, StringComparison.OrdinalIgnoreCase);
            RenderActiveView();
        }

        private void RenderActiveView()
        {
            if (_snapshot == null) return;

            var visibleRoutes = GetVisibleRoutes();
            BuildHeaderSummary(visibleRoutes);
            BuildQuickGroupButtons();
            PopulateRoutesList(visibleRoutes);
            PopulateDiagnostics();
            RebuildPlanAndPreview();
        }

        private List<AssociationRoute> GetVisibleRoutes()
        {
            if (_snapshot == null) return new List<AssociationRoute>();
            if (string.Equals(_activeView, ProductIds.All, StringComparison.OrdinalIgnoreCase))
            {
                return _snapshot.Routes.ToList();
            }
            return _snapshot.Routes
                .Where(r => string.Equals(r.ProductId, _activeView, StringComparison.OrdinalIgnoreCase))
                .ToList();
        }

        private void BuildHeaderSummary(List<AssociationRoute> visibleRoutes)
        {
            int distinctExts = visibleRoutes.Select(r => r.Extension).Distinct(StringComparer.OrdinalIgnoreCase).Count();
            int explicitBlocked = visibleRoutes.Count(r => r.IsBlockedByCurrentDefault);
            int implicitFallback = visibleRoutes.Count(r => r.DefaultOwnership == DefaultOwnershipKind.ImplicitSoleFallback);
            int totalSlots = visibleRoutes.Sum(r => r.Advertisements.Count);

            var sb = new StringBuilder();
            if (_activeView == ProductIds.All)
            {
                _lblViewTitle.Text = Strings.ViewTitleAll;
                sb.AppendFormat(Strings.SummaryAllFormat, visibleRoutes.Count, distinctExts, totalSlots, explicitBlocked, implicitFallback);
            }
            else if (_activeView == ProductIds.WorkBuddy)
            {
                _snapshot.Products.TryGetValue(ProductIds.WorkBuddy, out ProductInstallInfo wb);
                string verLabel = wb != null && wb.IsInstalled ? (wb.ActiveVersion ?? Strings.LabelInstalledSuffix) : Strings.LabelNotInstalledSuffix;
                _lblViewTitle.Text = string.Format(Strings.ViewTitleWorkBuddyFormat, verLabel);
                string markerSummary = _snapshot.WorkBuddyMarker != null ? _snapshot.WorkBuddyMarker.Status.ToString() : "N/A";
                sb.AppendFormat(Strings.SummaryWorkBuddyFormat, visibleRoutes.Count, distinctExts, totalSlots, markerSummary);
            }
            else
            {
                _snapshot.Products.TryGetValue(ProductIds.Doubao, out ProductInstallInfo db);
                string verLabel = db != null && db.IsInstalled ? (db.ActiveVersion ?? Strings.LabelInstalledSuffix) : Strings.LabelNotInstalledSuffix;
                _lblViewTitle.Text = string.Format(Strings.ViewTitleDoubaoFormat, verLabel);
                string suffix = db != null && !string.IsNullOrEmpty(db.DynamicBrowserSuffix) ? db.DynamicBrowserSuffix : "<未检出>";
                sb.AppendFormat(Strings.SummaryDoubaoFormat, visibleRoutes.Count, distinctExts, totalSlots, suffix);
            }

            if (_snapshot.RunningTargetProcesses.Count > 0)
            {
                sb.AppendFormat(
                    Strings.SummaryRunningProcessWarnFormat,
                    string.Join(", ", _snapshot.RunningTargetProcesses.Select(p => p.ProcessName + "#" + p.Pid)));
            }
            else
            {
                sb.Append(Strings.SummaryIdleHint);
            }

            _lblSummaryBanner.Text = sb.ToString();
        }

        private void BuildQuickGroupButtons()
        {
            _groupQuickBar.SuspendLayout();
            try
            {
                _groupQuickBar.Controls.Clear();
                AddQuickButton(Strings.BtnSelectRecommended, () => ApplyQuickSelection("recommended"));
                AddQuickButton(Strings.BtnSelectAllView, () => ApplyQuickSelection("all"));
                AddQuickButton(Strings.BtnClearView, () => ApplyQuickSelection("none"));

                if (_activeView == ProductIds.Doubao || _activeView == ProductIds.All)
                {
                    AddQuickButton(Strings.BtnDoubaoDocs, () => ToggleGroupSelection(DoubaoAdapter.GroupDocsId, true));
                    AddQuickButton(Strings.BtnDoubaoImage, () => ToggleGroupSelection(DoubaoAdapter.GroupImageId, true));
                    AddQuickButton(Strings.BtnDoubaoBrowserToggle, () => ToggleGroupSelection(DoubaoAdapter.GroupBrowserId, null));
                }
            }
            finally
            {
                _groupQuickBar.ResumeLayout(true);
            }
        }

        private void AddQuickButton(string text, Action onClick)
        {
            var btn = new Button
            {
                Text = text,
                AutoSize = true,
                Padding = SPad(8, 2, 8, 2),
                Margin = new Padding(0, 0, S(6), S(4)),
                FlatStyle = FlatStyle.System
            };
            btn.Click += (s, e) => onClick();
            _groupQuickBar.Controls.Add(btn);
        }

        private void ApplyQuickSelection(string mode)
        {
            var visible = GetVisibleRoutes();
            foreach (var r in visible)
            {
                if (mode == "none")
                {
                    _checkedRouteIds.Remove(r.RouteId);
                }
                else if (mode == "recommended")
                {
                    if (r.PreselectedByDefault && r.OwnershipVerified && !r.IsBlockedByCurrentDefault)
                        _checkedRouteIds.Add(r.RouteId);
                    else
                        _checkedRouteIds.Remove(r.RouteId);
                }
                else if (mode == "all")
                {
                    if (r.OwnershipVerified && !r.IsBlockedByCurrentDefault)
                        _checkedRouteIds.Add(r.RouteId);
                }
            }
            PopulateRoutesList(visible);
            RebuildPlanAndPreview();
        }

        private void ToggleGroupSelection(string groupId, bool? forceValue)
        {
            var targets = _snapshot.Routes
                .Where(r => string.Equals(r.GroupId, groupId, StringComparison.OrdinalIgnoreCase) &&
                            r.OwnershipVerified && !r.IsBlockedByCurrentDefault)
                .ToList();
            if (targets.Count == 0) return;

            bool targetChecked = forceValue ?? !targets.All(r => _checkedRouteIds.Contains(r.RouteId));
            foreach (var r in targets)
            {
                if (targetChecked) _checkedRouteIds.Add(r.RouteId);
                else _checkedRouteIds.Remove(r.RouteId);
            }
            PopulateRoutesList(GetVisibleRoutes());
            RebuildPlanAndPreview();
        }

        private void PopulateRoutesList(List<AssociationRoute> routes)
        {
            _suppressItemCheckedEvent = true;
            _lvRoutes.BeginUpdate();
            try
            {
                _lvRoutes.Items.Clear();
                foreach (var r in routes)
                {
                    bool canClean = r.OwnershipVerified && !r.IsBlockedByCurrentDefault;
                    string effText = r.EffectiveAssociation != null && !string.IsNullOrEmpty(r.EffectiveAssociation.EffectiveProgId)
                        ? r.EffectiveAssociation.EffectiveProgId
                        : (r.EffectiveAssociation?.FriendlyAppName ?? Strings.EffectiveNone);

                    var statusParts = new List<string>();
                    if (r.IsBlockedByCurrentDefault) statusParts.Add(Strings.TagExplicitBlocked);
                    else if (!r.OwnershipVerified) statusParts.Add(Strings.TagUnverifiedReadOnly);
                    else if (r.DefaultOwnership == DefaultOwnershipKind.ImplicitSoleFallback) statusParts.Add(Strings.TagImplicitFallback);
                    else statusParts.Add(Strings.TagCleanable);

                    if (r.HasDualRouteInSameProduct) statusParts.Add(Strings.TagDualRouteSameApp);
                    if (r.HasCrossProductOverlap) statusParts.Add(Strings.TagCrossAppOverlap);
                    if (r.GroupId == DoubaoAdapter.GroupImageId) statusParts.Add(Strings.TagCloudRetrigger);
                    if (r.GroupId == DoubaoAdapter.GroupBrowserId) statusParts.Add(Strings.TagKeepUrlProtocols);

                    var item = new ListViewItem(r.ProductDisplayName)
                    {
                        Tag = r,
                        Checked = canClean && _checkedRouteIds.Contains(r.RouteId)
                    };
                    item.SubItems.Add(r.GroupDisplayName);
                    item.SubItems.Add(r.Extension);
                    item.SubItems.Add(r.ProgId);
                    item.SubItems.Add(r.Advertisements.Count.ToString());
                    item.SubItems.Add(effText);
                    item.SubItems.Add(string.Join(" · ", statusParts));

                    if (r.IsBlockedByCurrentDefault)
                    {
                        item.ForeColor = Color.FromArgb(180, 40, 40);
                        item.BackColor = Color.FromArgb(255, 242, 242);
                    }
                    else if (!r.OwnershipVerified)
                    {
                        item.ForeColor = Color.FromArgb(130, 130, 130);
                    }
                    else if (r.DefaultOwnership == DefaultOwnershipKind.ImplicitSoleFallback)
                    {
                        item.BackColor = Color.FromArgb(242, 248, 255);
                    }
                    else if (r.HasDualRouteInSameProduct)
                    {
                        item.BackColor = Color.FromArgb(255, 252, 240);
                    }

                    _lvRoutes.Items.Add(item);
                }
            }
            finally
            {
                _lvRoutes.EndUpdate();
                _suppressItemCheckedEvent = false;
            }
        }

        private void LvRoutes_ItemCheck(object sender, ItemCheckEventArgs e)
        {
            if (_suppressItemCheckedEvent) return;
            var route = _lvRoutes.Items[e.Index].Tag as AssociationRoute;
            if (route == null) return;
            if (e.NewValue == CheckState.Checked && (!route.OwnershipVerified || route.IsBlockedByCurrentDefault))
            {
                e.NewValue = CheckState.Unchecked;
                MessageBox.Show(
                    this,
                    route.IsBlockedByCurrentDefault ? route.BlockReason : ("归属未验证，禁止清理：\r\n" + route.OwnershipReason),
                    Strings.DialogPolicyBlockedTitle,
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Warning);
            }
        }

        private void LvRoutes_ItemChecked(object sender, ItemCheckedEventArgs e)
        {
            if (_suppressItemCheckedEvent) return;
            var route = e.Item.Tag as AssociationRoute;
            if (route == null) return;

            if (e.Item.Checked) _checkedRouteIds.Add(route.RouteId);
            else _checkedRouteIds.Remove(route.RouteId);

            RebuildPlanAndPreview();
        }

        private void RebuildPlanAndPreview()
        {
            if (_snapshot == null) return;

            IEnumerable<string> scopedIds = _activeView == ProductIds.All
                ? _checkedRouteIds
                : _checkedRouteIds.Where(id => id.StartsWith(_activeView + "|", StringComparison.OrdinalIgnoreCase));

            _currentPlan = _planner.BuildPlan(_snapshot, scopedIds);

            _lblPlanHeader.Text = string.Format(
                Strings.PreviewHeaderFormat,
                _currentPlan.PlanId,
                _currentPlan.Operations.Count,
                _currentPlan.SkippedRoutes.Count,
                _currentPlan.ResidualRoutes.Count);

            if (_currentPlan.ResidualRoutes.Count > 0)
            {
                _txtResidualBanner.Text = string.Join("\r\n", _currentPlan.ResidualRoutes.Select(r => "• " + r.Message));
                _txtResidualBanner.BackColor = Color.FromArgb(255, 250, 232);
            }
            else
            {
                _txtResidualBanner.Text = Strings.PreviewNoResidual;
                _txtResidualBanner.BackColor = Color.FromArgb(243, 250, 245);
            }

            _lvPreviewOps.BeginUpdate();
            try
            {
                _lvPreviewOps.Items.Clear();
                foreach (var op in _currentPlan.Operations)
                {
                    var item = new ListViewItem(op.OperationId);
                    item.SubItems.Add("DeleteValue");
                    item.SubItems.Add(RegistryValueSnapshot.FormatHivePrefix(op.Preimage.Hive) + " / " + op.Preimage.View);
                    item.SubItems.Add(op.Preimage.SubKeyPath);
                    item.SubItems.Add(op.Preimage.ValueName);
                    item.SubItems.Add(op.Preimage.Kind.ToString());
                    item.SubItems.Add(op.Preimage.DisplayValue);
                    _lvPreviewOps.Items.Add(item);
                }
            }
            finally
            {
                _lvPreviewOps.EndUpdate();
            }

            _btnExecute.Enabled = _currentPlan.Operations.Count > 0;
            string viewName = _activeView == ProductIds.All
                ? Strings.NavAllTitle
                : (_activeView == ProductIds.WorkBuddy ? Strings.NavWorkBuddyTitle : Strings.NavDoubaoTitle);
            _lblBottomStatus.Text = string.Format(
                Strings.BottomStatusFormat,
                _snapshot.ScannedAtUtc.ToLocalTime(),
                viewName,
                _currentPlan.Operations.Count,
                _currentPlan.PlanId);
        }

        private void PopulateDiagnostics()
        {
            if (_snapshot == null) return;

            var sb = new StringBuilder();
            var m = _snapshot.WorkBuddyMarker;
            sb.AppendLine(Strings.MarkerSectionHeader);
            if (m == null || m.Status == MarkerMatchStatus.NotApplicable)
            {
                sb.AppendLine(Strings.MarkerNotApplicable);
            }
            else
            {
                sb.AppendLine(string.Format(Strings.MarkerSummaryFormat,
                    m.Status, m.SegmentCount, m.MarkerAppVersion ?? "-", m.MarkerScope ?? "-", m.MarkerExtensions.Count));
                sb.AppendLine(Strings.MarkerAdvicePrefix + m.Advice);
                if (m.MismatchReasons.Count > 0)
                {
                    sb.AppendLine(Strings.MarkerMismatchPrefix + string.Join("; ", m.MismatchReasons));
                }
            }
            _txtMarkerDetails.Text = sb.ToString();

            var filteredFindings = _activeView == ProductIds.All
                ? _snapshot.Findings
                : _snapshot.Findings.Where(f => string.Equals(f.ProductId, _activeView, StringComparison.OrdinalIgnoreCase)).ToList();

            _lvDiagnostics.BeginUpdate();
            try
            {
                _lvDiagnostics.Items.Clear();
                foreach (var f in filteredFindings)
                {
                    var item = new ListViewItem(f.Category);
                    item.SubItems.Add(f.ProductId);
                    item.SubItems.Add(f.Severity);
                    item.SubItems.Add(f.Title);
                    item.SubItems.Add(f.Location ?? string.Empty);
                    item.SubItems.Add(f.Detail ?? string.Empty);
                    if (f.Severity == "Warning") item.ForeColor = Color.FromArgb(165, 80, 0);
                    else if (f.Severity == "Protected") item.ForeColor = Color.FromArgb(20, 100, 60);
                    _lvDiagnostics.Items.Add(item);
                }
            }
            finally
            {
                _lvDiagnostics.EndUpdate();
            }
        }

        private void ExecuteCurrentPlan()
        {
            if (_currentPlan == null || _currentPlan.Operations.Count == 0)
            {
                MessageBox.Show(this, "当前没有可执行的清理操作。", Strings.AppName, MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }

            string backupDir = _txtBackupDir.Text.Trim();
            if (string.IsNullOrEmpty(backupDir))
            {
                backupDir = _journalStore.GetDefaultJournalDirectory(_env);
                _txtBackupDir.Text = backupDir;
            }

            var confirmMsg = new StringBuilder();
            confirmMsg.AppendLine("即将执行【安全仅删值清理】：");
            confirmMsg.AppendLine("• 计划标识：" + _currentPlan.PlanId);
            confirmMsg.AppendLine("• 拟删除注册表值数量：" + _currentPlan.Operations.Count + " 项（严禁删树、不碰 UserChoice/私有协议/自动更新）");
            confirmMsg.AppendLine("• 事务回滚日志目录：" + backupDir);
            if (_currentPlan.ResidualRoutes.Count > 0)
            {
                confirmMsg.AppendLine("• 残余路由提醒：" + _currentPlan.ResidualRoutes.Count + " 条（请查看预览页确认）");
            }
            confirmMsg.AppendLine();
            confirmMsg.Append("确认先写入并校验事务日志，再执行清理吗？");

            if (MessageBox.Show(this, confirmMsg.ToString(), Strings.DialogConfirmCleanTitle, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes)
            {
                return;
            }

            Cursor = Cursors.WaitCursor;
            try
            {
                ExecutionResult res = _executor.Execute(_currentPlan, backupDir, allowRunningProcessOverride: false);

                if (res.BlockedByRunningProcess)
                {
                    DialogResult overrideAnswer = MessageBox.Show(
                        this,
                        res.SummaryMessage + "\r\n\r\n强烈建议先完全退出对应软件再点击“否”取消。\r\n是否仍要忽略运行中进程警告强行继续？（不推荐，绝不会强杀进程）",
                        Strings.DialogRunningProcTitle,
                        MessageBoxButtons.YesNo,
                        MessageBoxIcon.Warning,
                        MessageBoxDefaultButton.Button2);
                    if (overrideAnswer == DialogResult.Yes)
                    {
                        res = _executor.Execute(_currentPlan, backupDir, allowRunningProcessOverride: true);
                    }
                    else
                    {
                        return;
                    }
                }

                MessageBoxIcon icon = res.Succeeded ? MessageBoxIcon.Information : MessageBoxIcon.Warning;
                string body = res.SummaryMessage +
                              (string.IsNullOrEmpty(res.JournalPath) ? "" : "\r\n\r\n事务日志：" + res.JournalPath);
                MessageBox.Show(this, body, res.Succeeded ? Strings.DialogCleanDoneTitle : Strings.DialogCleanAbortedTitle, MessageBoxButtons.OK, icon);

                RunReadOnlyScan(resetSelectionToRecommended: false);
            }
            finally
            {
                Cursor = Cursors.Default;
            }
        }

        private void ExportRedactedReport()
        {
            if (_snapshot == null) return;
            using (var sfd = new SaveFileDialog
            {
                Title = "导出脱敏只读诊断报告",
                Filter = "JSON 报告 (*.json)|*.json",
                FileName = "HarnessCleaner-Report-" + DateTime.Now.ToString("yyyyMMdd-HHmmss") + ".json"
            })
            {
                if (sfd.ShowDialog(this) != DialogResult.OK) return;
                try
                {
                    string json = ReportExporter.BuildRedactedJsonReport(_snapshot, _currentPlan, _env);
                    _fs.WriteAllTextAtomic(sfd.FileName, json);
                    MessageBox.Show(this, "已导出脱敏诊断报告至：\r\n" + sfd.FileName, Strings.DialogExportSuccessTitle, MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
                catch (Exception ex)
                {
                    MessageBox.Show(this, "导出失败：" + ex.Message, Strings.AppName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                }
            }
        }

        private void BrowseBackupDirectory()
        {
            using (var fbd = new FolderBrowserDialog
            {
                Description = "选择事务备份日志（Journal）本地私有存储目录",
                SelectedPath = _txtBackupDir.Text
            })
            {
                if (fbd.ShowDialog(this) == DialogResult.OK && !string.IsNullOrWhiteSpace(fbd.SelectedPath))
                {
                    _txtBackupDir.Text = fbd.SelectedPath;
                    RefreshJournalList();
                }
            }
        }

        private void RefreshJournalList()
        {
            _lvJournals.BeginUpdate();
            try
            {
                _lvJournals.Items.Clear();
                _txtJournalDetail.Clear();
                string dir = _txtBackupDir.Text.Trim();
                foreach (string file in _journalStore.ListJournalFiles(dir))
                {
                    var item = new ListViewItem(Path.GetFileName(file)) { Tag = file };
                    try
                    {
                        var doc = _journalStore.LoadAndValidateForHost(file, _env);
                        item.SubItems.Add(doc.CreatedUtc);
                        item.SubItems.Add(doc.Status.ToString());
                        item.SubItems.Add(doc.Entries.Count.ToString());
                        item.SubItems.Add(doc.PlanId);
                    }
                    catch (Exception ex)
                    {
                        item.SubItems.Add("-");
                        item.SubItems.Add("校验失败: " + ex.Message);
                        item.SubItems.Add("-");
                        item.SubItems.Add("-");
                        item.ForeColor = Color.FromArgb(180, 40, 40);
                    }
                    _lvJournals.Items.Add(item);
                }
            }
            finally
            {
                _lvJournals.EndUpdate();
            }
        }

        private void ShowSelectedJournalDetail()
        {
            if (_lvJournals.SelectedItems.Count == 0) return;
            string path = _lvJournals.SelectedItems[0].Tag as string;
            if (string.IsNullOrEmpty(path) || !_fs.FileExists(path)) return;
            try
            {
                _txtJournalDetail.Text = _fs.ReadAllText(path);
            }
            catch (Exception ex)
            {
                _txtJournalDetail.Text = "读取失败: " + ex.Message;
            }
        }

        private void RollbackSelectedJournal()
        {
            string journalPath = null;
            if (_lvJournals.SelectedItems.Count > 0)
            {
                journalPath = _lvJournals.SelectedItems[0].Tag as string;
            }
            else
            {
                using (var ofd = new OpenFileDialog
                {
                    Title = "选择要安全回滚的事务日志文件",
                    Filter = "Harness Cleaner 事务日志 (*.journal.json)|*.journal.json|所有 JSON (*.json)|*.json"
                })
                {
                    if (ofd.ShowDialog(this) == DialogResult.OK)
                    {
                        journalPath = ofd.FileName;
                    }
                }
            }

            if (string.IsNullOrEmpty(journalPath)) return;

            if (MessageBox.Show(
                this,
                "即将对以下事务日志执行安全回滚：\r\n" + journalPath +
                "\r\n\r\n仅恢复当前状态仍等于清理后预期结果的项；若某项已被第三方软件或用户写入新值，将自动跳过并报告冲突，绝不覆盖新值。\r\n确认继续？",
                Strings.DialogConfirmRollbackTitle,
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question) != DialogResult.Yes)
            {
                return;
            }

            Cursor = Cursors.WaitCursor;
            try
            {
                ExecutionResult res = _executor.Rollback(journalPath);
                string detailText = res.Details.Count > 0 ? ("\r\n\r\n" + string.Join("\r\n", res.Details.Take(15))) : string.Empty;
                MessageBox.Show(
                    this,
                    res.SummaryMessage + detailText,
                    res.Succeeded ? Strings.DialogRollbackDoneTitle : Strings.DialogRollbackWarnTitle,
                    MessageBoxButtons.OK,
                    res.Succeeded ? MessageBoxIcon.Information : MessageBoxIcon.Warning);

                RunReadOnlyScan(resetSelectionToRecommended: false);
            }
            finally
            {
                Cursor = Cursors.Default;
            }
        }

        private static void OpenDefaultAppsSettings()
        {
            try
            {
                Process.Start(new ProcessStartInfo("ms-settings:defaultapps") { UseShellExecute = true });
            }
            catch { }
        }

        private Button CreateActionButton(string text, bool primary)
        {
            var btn = new Button
            {
                Text = text,
                AutoSize = true,
                Height = S(34),
                Padding = SPad(12, 0, 12, 0),
                Margin = new Padding(S(8), S(2), 0, 0),
                FlatStyle = primary ? FlatStyle.Flat : FlatStyle.System
            };
            if (primary)
            {
                btn.BackColor = Color.FromArgb(15, 98, 254);
                btn.ForeColor = Color.White;
                btn.FlatAppearance.BorderSize = 0;
            }
            return btn;
        }
    }
}
