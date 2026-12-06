using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using Microsoft.Win32;
using System.Diagnostics;
using System.Drawing.Drawing2D;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace WebViewBrowser;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        try
        {
        ApplicationConfiguration.Initialize();
        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
        Application.ThreadException += (_, e) => LogCrash(e.Exception);
        AppDomain.CurrentDomain.UnhandledException += (_, e) => LogCrash(e.ExceptionObject as Exception);
        string parent = Arg(args, "--parent-hwnd");
        string url = Arg(args, "--url") ?? "https://cn.bing.com/?mkt=zh-CN";
        string dataDir = Arg(args, "--data-dir") ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "WebImageCrawler", "webview2");
        string profile = Arg(args, "--profile") ?? "Default";
        string fixedRuntime = Arg(args, "--fixed-runtime");
        bool incognito = args.Any(a => a.Equals("--incognito", StringComparison.OrdinalIgnoreCase));
        using var form = new BrowserForm(
            long.TryParse(parent, out var hwnd) ? (IntPtr)hwnd : IntPtr.Zero,
            url, dataDir, profile, fixedRuntime, incognito);
        Application.Run(form);
        }
        catch (Exception ex)
        {
            LogCrash(ex);
            MessageBox.Show("WebView2 浏览器启动失败：\n" + ex, "Edge 浏览器中心", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    public static void LogCrash(Exception ex)
    {
        try
        {
            var path = Path.Combine(AppContext.BaseDirectory, "host-error.log");
            File.AppendAllText(path, DateTime.Now.ToString("s") + " " + ex + Environment.NewLine);
        }
        catch { }
    }

    private static string Arg(string[] args, string name)
    {
        for (int i = 0; i < args.Length - 1; i++)
            if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
                return args[i + 1];
        return null;
    }
}

internal static class Bridge
{
    private static readonly object Sync = new();

    public static void Emit(object payload)
    {
        try
        {
            lock (Sync)
            {
                Console.Out.WriteLine(JsonSerializer.Serialize(payload));
                Console.Out.Flush();
            }
        }
        catch { }
    }

    public static void Error(string message) => Emit(new { @event = "error", message });
}

internal static class Theme
{
    public static bool Light { get; private set; }
    public static Color Bg => Light ? Color.FromArgb(245, 247, 251) : Color.FromArgb(14, 17, 23);
    public static Color BgAlt => Light ? Color.White : Color.FromArgb(17, 22, 31);
    public static Color Panel => Light ? Color.FromArgb(230, 236, 246) : Color.FromArgb(21, 27, 38);
    public static Color Card => Light ? Color.White : Color.FromArgb(26, 33, 48);
    public static Color CardHover => Light ? Color.FromArgb(243, 247, 255) : Color.FromArgb(31, 40, 57);
    public static Color Border => Light ? Color.FromArgb(221, 228, 239) : Color.FromArgb(39, 48, 63);
    public static Color BorderLight => Light ? Color.FromArgb(195, 207, 227) : Color.FromArgb(51, 64, 90);
    public static Color Text => Light ? Color.FromArgb(27, 36, 54) : Color.FromArgb(233, 238, 251);
    public static Color Sub => Light ? Color.FromArgb(93, 106, 130) : Color.FromArgb(139, 150, 171);
    public static Color Accent => Light ? Color.FromArgb(47, 111, 228) : Color.FromArgb(79, 140, 255);
    public static Color AccentHover => Light ? Color.FromArgb(75, 134, 239) : Color.FromArgb(107, 161, 255);
    public static Color Success => Light ? Color.FromArgb(23, 164, 94) : Color.FromArgb(47, 191, 113);
    public static Color Danger => Light ? Color.FromArgb(214, 69, 69) : Color.FromArgb(239, 91, 91);

    public static void Detect()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(
                @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
            Light = Convert.ToInt32(key?.GetValue("AppsUseLightTheme") ?? 0) == 1;
        }
        catch { Light = false; }
    }
}

internal sealed class BrowserTab
{
    public TabPage Page { get; init; }
    public WebView2 Web { get; init; }
    public string Title { get; set; } = "新标签页";
    public string Url { get; set; } = "";
    public bool Loading { get; set; }
}

internal sealed class BrowserForm : Form
{
    private readonly IntPtr _parent;
    private readonly string _dataRoot;
    private readonly string _startUrl;
    private readonly string _fixedRuntime;
    private readonly bool _startIncognito;

    private readonly TabStrip _tabs = new();
    private readonly Panel _topPanel = new();
    private readonly Panel _toolbar = new();
    private readonly Panel _content = new();
    private readonly Panel _rightPanel = new();
    private readonly FlowLayoutPanel _thumbs = new();
    private readonly Label _imgCount = new();
    private readonly CheckBox _selectAll = new();
    private Button _sendBtn = new();
    private readonly Panel _downloadPanel = new();
    private readonly FlowLayoutPanel _downloadRows = new();
    private readonly Label _status = new();
    private readonly Label _statusRight = new();
    private readonly ProgressBar _progress = new();
    private readonly TextBox _address = new();
    private Button _backBtn = new();
    private Button _forwardBtn = new();
    private Button _reloadBtn = new();
    private Button _starBtn = new();
    private readonly SplitContainer _split = new();
    private readonly System.Windows.Forms.Timer _watch = new() { Interval = 250 };
    private readonly List<BrowserTab> _tabList = new();
    private readonly Stack<(string Url, string Title)> _closed = new();
    private readonly List<string> _extracted = new();
    private readonly HttpClient _http = new() { Timeout = TimeSpan.FromSeconds(12) };

    private CoreWebView2Environment _env;
    private string _profile;
    private string _profileDir;
    private string _downloadDir;
    private bool _incognito;
    private bool _incognitoTemp;
    private bool _fullscreen;
    private DateTime _startedAt = DateTime.UtcNow;
    private int _createdTabs;
    private bool _restoring;
    private bool _settingsOpen;
    private readonly string _sessionPath;
    private readonly string _favoritesPath;
    private readonly string _historyPath;

    [DllImport("user32.dll", SetLastError = true)]
    private static extern IntPtr SetParent(IntPtr child, IntPtr parent);
    [DllImport("user32.dll", SetLastError = true)]
    private static extern int GetWindowLong(IntPtr hWnd, int index);
    [DllImport("user32.dll", SetLastError = true)]
    private static extern int SetWindowLong(IntPtr hWnd, int index, int value);
    [DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr hWnd, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")]
    private static extern bool GetClientRect(IntPtr hWnd, out RECT rc);
    [DllImport("user32.dll")]
    private static extern bool IsWindow(IntPtr hWnd);

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT { public int Left, Top, Right, Bottom; public int Width => Right - Left; public int Height => Bottom - Top; }

    private const int GWL_STYLE = -16, GWL_EXSTYLE = -20;
    private const int WS_CHILD = 0x40000000, WS_VISIBLE = 0x10000000;
    private const int WS_CAPTION = 0x00C00000, WS_THICKFRAME = 0x00040000;
    private const int WS_POPUP = unchecked((int)0x80000000);
    private const int WS_EX_APPWINDOW = 0x00040000, WS_EX_TOOLWINDOW = 0x00000080;
    private const uint SWP_FRAMECHANGED = 0x0020, SWP_SHOWWINDOW = 0x0040;
    private const uint SWP_NOZORDER = 0x0004, SWP_NOACTIVATE = 0x0010;

    public BrowserForm(IntPtr parent, string url, string dataRoot, string profile, string fixedRuntime, bool incognito)
    {
        Theme.Detect();
        _parent = parent;
        _dataRoot = dataRoot;
        _startUrl = url;
        _profile = string.IsNullOrWhiteSpace(profile) ? "Default" : profile;
        _fixedRuntime = fixedRuntime;
        _startIncognito = incognito;

        Directory.CreateDirectory(_dataRoot);
        _profileDir = Path.Combine(_dataRoot, "profiles", _profile);
        Directory.CreateDirectory(_profileDir);
        _downloadDir = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads", "WebImageCrawler");
        Directory.CreateDirectory(_downloadDir);
        _sessionPath = Path.Combine(_profileDir, "session.json");
        _favoritesPath = Path.Combine(_profileDir, "favorites.json");
        _historyPath = Path.Combine(_profileDir, "history.json");

        Text = "Web 图片爬虫管理器 · Edge 浏览器中心";
        BackColor = Theme.Bg;
        ForeColor = Theme.Text;
        Font = new Font("Microsoft YaHei UI", 9.5f);
        StartPosition = FormStartPosition.Manual;
        Bounds = new Rectangle(80, 80, 1320, 860);
        FormBorderStyle = _parent == IntPtr.Zero ? FormBorderStyle.Sizable : FormBorderStyle.None;
        MinimumSize = new Size(900, 600);
        KeyPreview = true;
        if (_parent != IntPtr.Zero)
        {
            ShowInTaskbar = false;
            Bounds = new Rectangle(-32000, -32000, 1320, 860);
        }

        BuildUi();
        Shown += async (_, _) =>
        {
            if (_parent != IntPtr.Zero) AttachToParent();
            BeginInvoke(() =>
            {
                if (_split.Width > 760)
                {
                    _split.Panel2MinSize = 220;
                    _split.SplitterDistance = Math.Max(520, _split.Width - 310);
                }
            });
            _watch.Start();
            await InitializeAsync();
        };
        FormClosing += (_, _) =>
        {
            SaveSession();
            _watch.Stop();
            foreach (var tab in _tabList.ToList())
            {
                try { tab.Web.Dispose(); } catch { }
                try { tab.Page.Dispose(); } catch { }
            }
            _tabList.Clear();
            _env = null;
            CleanupIncognito();
        };
        KeyDown += OnKeyDown;
    }

    // ---------------- UI ----------------

    private void BuildUi()
    {
        var root = new TableLayoutPanel
        {
            Dock = DockStyle.Fill,
            ColumnCount = 1,
            RowCount = 5,
            BackColor = Theme.Bg,
            Padding = new Padding(0),
        };
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 38));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 46));
        root.RowStyles.Add(new RowStyle(SizeType.Percent, 100));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 0));
        root.RowStyles.Add(new RowStyle(SizeType.Absolute, 26));
        Controls.Add(root);

        // Tab strip
        _topPanel.Dock = DockStyle.Fill;
        _topPanel.BackColor = Theme.BgAlt;
        _topPanel.Padding = new Padding(6, 4, 6, 0);
        _tabs.Dock = DockStyle.Fill;
        _tabs.BackColor = Theme.BgAlt;
        _tabs.TabPages.Clear();
        _tabs.SelectedIndexChanged += (_, _) => ActivateSelectedTab();
        _tabs.CloseRequested += index => CloseTab(index);
        _tabs.Reordered += (from, to) => ReorderTabs(from, to);
        _tabs.MouseUp += (_, e) =>
        {
            if (e.Button == MouseButtons.Middle)
            {
                int i = HitTab(e.Location);
                if (i >= 0) CloseTab(i);
            }
            if (e.Button == MouseButtons.Right)
            {
                int i = HitTab(e.Location);
                ShowTabMenu(e.Location, i);
            }
        };
        var newTab = SmallButton("＋", "新建标签页 (Ctrl+T)", (_, _) => _ = CreateTabAsync(BingHome(), true));
        newTab.Dock = DockStyle.Right;
        newTab.Width = 38;
        newTab.Font = new Font("Segoe UI", 16f);
        _topPanel.Controls.Add(_tabs);
        _topPanel.Controls.Add(newTab);
        root.Controls.Add(_topPanel, 0, 0);

        // Toolbar
        _toolbar.Dock = DockStyle.Fill;
        _toolbar.BackColor = Theme.BgAlt;
        _toolbar.Padding = new Padding(8, 5, 8, 5);
        var bar = new Panel { Dock = DockStyle.Fill, BackColor = Theme.BgAlt };
        _toolbar.Controls.Add(bar);

        _backBtn = SmallButton("←", "后退 (Alt+←)", (_, _) => GoBack());
        _forwardBtn = SmallButton("→", "前进 (Alt+→)", (_, _) => GoForward());
        _reloadBtn = SmallButton("⟳", "刷新 (F5)", (_, _) => Reload());
        var homeBtn = SmallButton("⌂", "Bing 首页", (_, _) => Navigate(BingHome()));
        var leftNav = new FlowLayoutPanel
        {
            Dock = DockStyle.Left,
            Width = 156,
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
            BackColor = Theme.BgAlt,
            Padding = new Padding(0),
            Margin = new Padding(0),
        };
        foreach (var navBtn in new[] { _backBtn, _forwardBtn, _reloadBtn, homeBtn })
        {
            navBtn.Size = new Size(36, 34);
            navBtn.Font = new Font("Microsoft YaHei UI", 15f, FontStyle.Bold);
            navBtn.ForeColor = Color.White;
            navBtn.TextAlign = ContentAlignment.MiddleCenter;
            navBtn.Padding = new Padding(0);
            leftNav.Controls.Add(navBtn);
        }

        _starBtn = SmallButton("☆", "收藏当前网页", (_, _) => ToggleFavorite());
        _starBtn.Size = new Size(34, 34);
        _starBtn.Font = new Font("Segoe UI Symbol", 13f);
        var dlBtn = SmallButton("下载", "浏览器下载中心", (_, _) => ToggleDownloads());
        dlBtn.Size = new Size(46, 34);
        dlBtn.Font = new Font("Microsoft YaHei UI", 8.5f);
        var favBtn = SmallButton("收藏", "收藏夹", (_, _) => ShowFavorites());
        favBtn.Size = new Size(46, 34);
        favBtn.Font = new Font("Microsoft YaHei UI", 8.5f);
        var settingsBtn = SmallButton("设置", "浏览器设置 / 配置文件", (_, _) => ShowSettings());
        settingsBtn.Size = new Size(46, 34);
        settingsBtn.Font = new Font("Microsoft YaHei UI", 8.5f);
        var profileBtn = SmallButton("配置", "切换或管理浏览器配置文件", (_, _) => ShowProfiles());
        profileBtn.Size = new Size(46, 34);
        profileBtn.Font = new Font("Microsoft YaHei UI", 8.5f);
        var fullBtn = SmallButton("全屏", "全屏显示网页 (F11)", (_, _) => ToggleFullscreen());
        fullBtn.Size = new Size(46, 34);
        fullBtn.Font = new Font("Microsoft YaHei UI", 8.5f);
        var rightNav = new FlowLayoutPanel
        {
            Dock = DockStyle.Right,
            Width = 286,
            FlowDirection = FlowDirection.LeftToRight,
            WrapContents = false,
            BackColor = Theme.BgAlt,
            Padding = new Padding(0),
            Margin = new Padding(0),
        };
        rightNav.Controls.AddRange(new Control[] { _starBtn, dlBtn, favBtn, settingsBtn, profileBtn, fullBtn });

        var addressPanel = new Panel
        {
            Dock = DockStyle.Fill,
            BackColor = Theme.Card,
            Padding = new Padding(10, 4, 8, 4),
            Margin = new Padding(4, 0, 4, 0),
        };
        addressPanel.Paint += (_, e) => DrawRound(e.Graphics, addressPanel.ClientRectangle, 9, Theme.Card, Theme.Border);
        _address.BorderStyle = BorderStyle.None;
        _address.BackColor = Theme.Card;
        _address.ForeColor = Theme.Text;
        _address.Font = new Font("Microsoft YaHei UI", 10f);
        _address.Dock = DockStyle.Fill;
        _address.PlaceholderText = "输入网址，或输入关键词使用 Bing 搜索";
        _address.KeyDown += (_, e) =>
        {
            if (e.KeyCode == Keys.Enter) { e.SuppressKeyPress = true; Navigate(_address.Text); }
            if (e.KeyCode == Keys.Escape) { UpdateAddress(); }
        };
        _address.Enter += (_, _) => _address.SelectAll();
        addressPanel.Controls.Add(_address);

        var goBtn = new AccentButton
        {
            Text = "访问",
            Dock = DockStyle.Right,
            Width = 58,
            Font = new Font("Microsoft YaHei UI", 9f, FontStyle.Bold),
            Cursor = Cursors.Hand,
        };
        goBtn.Click += (_, _) => Navigate(_address.Text);

        bar.Controls.Add(addressPanel);
        bar.Controls.Add(goBtn);
        bar.Controls.Add(rightNav);
        bar.Controls.Add(leftNav);
        root.Controls.Add(_toolbar, 0, 1);

        // Content split
        _split.Dock = DockStyle.Fill;
        _split.BackColor = Theme.Border;
        _split.SplitterWidth = 1;
        _split.Panel1MinSize = 420;
        _split.Panel1.BackColor = Theme.BgAlt;
        _split.Panel2.BackColor = Theme.BgAlt;
        _split.Resize += (_, _) => { if (!_fullscreen && _rightPanel.Visible && _split.Width > 760) _split.SplitterDistance = Math.Max(520, _split.Width - 310); };
        root.Controls.Add(_split, 0, 2);

        _content.Dock = DockStyle.Fill;
        _content.BackColor = Theme.BgAlt;
        _split.Panel1.Controls.Add(_content);

        BuildRightPanel();
        _split.Panel2.Controls.Add(_rightPanel);

        // Downloads panel
        _downloadPanel.Dock = DockStyle.Fill;
        _downloadPanel.BackColor = Theme.BgAlt;
        _downloadPanel.Visible = false;
        _downloadPanel.Padding = new Padding(8, 4, 8, 4);
        var dlHead = new Panel { Dock = DockStyle.Top, Height = 30, BackColor = Theme.BgAlt };
        var dlTitle = new Label { Text = "浏览器下载中心", ForeColor = Theme.Text, Font = new Font("Microsoft YaHei UI", 9.5f, FontStyle.Bold), Dock = DockStyle.Left, AutoSize = true, TextAlign = ContentAlignment.MiddleLeft };
        var openDl = SmallButton("打开下载目录", "在资源管理器中打开", (_, _) => OpenFolder(_downloadDir));
        openDl.Dock = DockStyle.Right; openDl.Width = 110;
        var clearDl = SmallButton("清除已完成", "清除下载记录", (_, _) => ClearCompleted());
        clearDl.Dock = DockStyle.Right; clearDl.Width = 92;
        dlHead.Controls.Add(dlTitle); dlHead.Controls.Add(openDl); dlHead.Controls.Add(clearDl);
        _downloadRows.Dock = DockStyle.Fill;
        _downloadRows.FlowDirection = FlowDirection.TopDown;
        _downloadRows.WrapContents = false;
        _downloadRows.AutoScroll = true;
        _downloadRows.BackColor = Theme.BgAlt;
        _downloadPanel.Controls.Add(_downloadRows);
        _downloadPanel.Controls.Add(dlHead);
        root.Controls.Add(_downloadPanel, 0, 3);

        // Status
        var statusPanel = new Panel { Dock = DockStyle.Fill, BackColor = Theme.BgAlt, Padding = new Padding(10, 0, 10, 0) };
        _status.Dock = DockStyle.Left;
        _status.AutoSize = true;
        _status.ForeColor = Theme.Sub;
        _status.Text = "WebView2 · 正在初始化…";
        _status.TextAlign = ContentAlignment.MiddleLeft;
        _statusRight.Dock = DockStyle.Right;
        _statusRight.AutoSize = true;
        _statusRight.ForeColor = Theme.Sub;
        _statusRight.Text = "WebView2 Runtime";
        _statusRight.TextAlign = ContentAlignment.MiddleRight;
        _progress.Dock = DockStyle.Right;
        _progress.Width = 120;
        _progress.Style = ProgressBarStyle.Continuous;
        _progress.Visible = false;
        statusPanel.Controls.Add(_status);
        statusPanel.Controls.Add(_statusRight);
        statusPanel.Controls.Add(_progress);
        root.Controls.Add(statusPanel, 0, 4);

        ApplyTheme(this);
    }

    private void BuildRightPanel()
    {
        _rightPanel.Dock = DockStyle.Fill;
        _rightPanel.BackColor = Theme.BgAlt;
        _rightPanel.Padding = new Padding(10, 8, 10, 8);
        var head = new Panel { Dock = DockStyle.Top, Height = 34, BackColor = Theme.BgAlt };
        var title = new Label { Text = "网页图片采集", Dock = DockStyle.Left, AutoSize = true, ForeColor = Theme.Text, Font = new Font("Microsoft YaHei UI", 10f, FontStyle.Bold), TextAlign = ContentAlignment.MiddleLeft };
        var collapse = SmallButton("收起", "收起图片面板", (_, _) => ToggleRightPanel(false));
        collapse.Dock = DockStyle.Right; collapse.Width = 50;
        var refresh = SmallButton("提取", "提取当前网页图片", (_, _) => _ = ExtractAsync(false));
        refresh.Dock = DockStyle.Right; refresh.Width = 50;
        head.Controls.Add(title); head.Controls.Add(collapse); head.Controls.Add(refresh);

        var sub = new Panel { Dock = DockStyle.Top, Height = 30, BackColor = Theme.BgAlt };
        _imgCount.Text = "尚未提取";
        _imgCount.Dock = DockStyle.Left;
        _imgCount.AutoSize = true;
        _imgCount.ForeColor = Theme.Sub;
        _imgCount.TextAlign = ContentAlignment.MiddleLeft;
        _selectAll.Text = "全选";
        _selectAll.Dock = DockStyle.Right;
        _selectAll.AutoSize = true;
        _selectAll.ForeColor = Theme.Sub;
        _selectAll.CheckedChanged += (_, _) => SetAllSelected(_selectAll.Checked);
        sub.Controls.Add(_imgCount);
        sub.Controls.Add(_selectAll);

        _thumbs.Dock = DockStyle.Fill;
        _thumbs.BackColor = Theme.BgAlt;
        _thumbs.AutoScroll = true;
        _thumbs.FlowDirection = FlowDirection.LeftToRight;
        _thumbs.WrapContents = true;
        _thumbs.Padding = new Padding(0, 2, 0, 2);

        var bottom = new Panel { Dock = DockStyle.Bottom, Height = 76, BackColor = Theme.BgAlt, Padding = new Padding(0, 6, 0, 0) };
        _sendBtn = new AccentButton();
        _sendBtn.Text = "发送到下载管理器";
        _sendBtn.Dock = DockStyle.Top;
        _sendBtn.Height = 34;
        _sendBtn.FlatStyle = FlatStyle.Flat;
        _sendBtn.UseVisualStyleBackColor = false;
        _sendBtn.BackColor = Theme.Accent;
        _sendBtn.ForeColor = Color.White;
        _sendBtn.FlatAppearance.BorderSize = 0;
        _sendBtn.Font = new Font("Microsoft YaHei UI", 9.5f, FontStyle.Bold);
        _sendBtn.Cursor = Cursors.Hand;
        _sendBtn.Click += (_, _) => SendSelected();
        var quick = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 30, FlowDirection = FlowDirection.LeftToRight, WrapContents = false, BackColor = Theme.BgAlt };
        quick.Controls.Add(SmallButton("下载全部", "下载当前页面全部图片", (_, _) => _ = ExtractAsync(true)));
        quick.Controls.Add(SmallButton("打开下载目录", "打开浏览器下载目录", (_, _) => OpenFolder(_downloadDir)));
        bottom.Controls.Add(_sendBtn);
        bottom.Controls.Add(quick);

        _rightPanel.Controls.Add(_thumbs);
        _rightPanel.Controls.Add(bottom);
        _rightPanel.Controls.Add(sub);
        _rightPanel.Controls.Add(head);
    }

    private static Button SmallButton(string text, string tip, EventHandler click)
    {
        var b = new Button
        {
            Text = text,
            FlatStyle = FlatStyle.Flat,
            UseVisualStyleBackColor = false,
            BackColor = Color.Transparent,
            ForeColor = Theme.Text,
            Font = new Font("Microsoft YaHei UI", 9f),
            Margin = new Padding(2, 0, 2, 0),
            Cursor = Cursors.Hand,
            TabStop = false,
        };
        b.FlatAppearance.BorderSize = 0;
        b.FlatAppearance.MouseOverBackColor = Theme.CardHover;
        b.Click += click;
        var tt = new ToolTip();
        tt.SetToolTip(b, tip);
        return b;
    }

    private static void ApplyTheme(Control root)
    {
        root.BackColor = Theme.Bg;
        root.ForeColor = Theme.Text;
        foreach (Control c in root.Controls)
        {
            if (c is Button b)
            {
                b.ForeColor = Theme.Text;
                if (b.BackColor == Color.Transparent) b.FlatAppearance.MouseOverBackColor = Theme.CardHover;
            }
            else if (c is TextBox t)
            {
                t.BackColor = Theme.Card; t.ForeColor = Theme.Text;
            }
            else if (c is Label l) l.ForeColor = Theme.Text;
            ApplyTheme(c);
        }
    }

    private static void DrawRound(Graphics g, Rectangle r, int radius, Color fill, Color border)
    {
        using var path = new GraphicsPath();
        int d = radius * 2;
        path.AddArc(r.X, r.Y, d, d, 180, 90);
        path.AddArc(r.Right - d - 1, r.Y, d, d, 270, 90);
        path.AddArc(r.Right - d - 1, r.Bottom - d - 1, d, d, 0, 90);
        path.AddArc(r.X, r.Bottom - d - 1, d, d, 90, 90);
        path.CloseFigure();
        using var b = new Pen(border);
        using var f = new SolidBrush(fill);
        g.FillPath(f, path);
        g.DrawPath(b, path);
    }

    // ---------------- WebView2 init ----------------

    private async Task InitializeAsync()
    {
        string version = null;
        try
        {
            version = CoreWebView2Environment.GetAvailableBrowserVersionString(
                string.IsNullOrWhiteSpace(_fixedRuntime) ? null : _fixedRuntime);
        }
        catch (Exception ex)
        {
            Bridge.Error("WebView2 Runtime 检测失败：" + ex.Message);
        }
        if (string.IsNullOrWhiteSpace(version))
        {
            _status.Text = "未检测到 Microsoft Edge WebView2 Runtime";
            _statusRight.Text = "需要安装 Runtime";
            Bridge.Error("未检测到 WebView2 Runtime。本程序使用 Microsoft Edge WebView2（Chromium）内核，不会回退到 QtWebEngine。请安装官方 Evergreen Runtime 后重试。");
            PromptInstallRuntime();
            return;
        }

        try
        {
            if (_startIncognito) EnterIncognito(start: true);
            await CreateEnvironmentAsync();
            _statusRight.Text = "WebView2 " + version.Split(' ')[0];
            var urls = LoadSession();
            if (_startIncognito || urls.Count == 0) urls = new List<string> { _startUrl };
            _restoring = true;
            foreach (var u in urls.Take(8)) await CreateTabAsync(u, activate: false);
            _restoring = false;
            if (_tabList.Count == 0) await CreateTabAsync(_startUrl, true);
            _tabs.SelectedIndex = 0;
            ActivateSelectedTab();
            SaveSession();
            _status.Text = "WebView2 已就绪 · 可正常登录、动态渲染与一键采集";
            Bridge.Emit(new { @event = "ready", engine = "WebView2", version, profile = _profile, incognito = _incognito });
            StartBridgeReader();
        }
        catch (Exception ex)
        {
            _status.Text = "WebView2 初始化失败：" + ex.Message;
            Bridge.Error("WebView2 初始化失败：" + ex.Message);
            MessageBox.Show(this, "WebView2 初始化失败：\n" + ex.Message, "Edge 浏览器中心",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }

    private async Task CreateEnvironmentAsync()
    {
        var options = new CoreWebView2EnvironmentOptions("--disable-features=msEdgeSyncPromo");
        _env = await CoreWebView2Environment.CreateAsync(
            string.IsNullOrWhiteSpace(_fixedRuntime) ? null : _fixedRuntime,
            _profileDir, options);
    }

    private void EnterIncognito(bool start)
    {
        _incognito = true;
        _incognitoTemp = true;
        _profileDir = Path.Combine(Path.GetTempPath(), "WebImageCrawler-WebView2-Incognito-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(_profileDir);
        if (!start) _status.Text = "隐私会话：关闭程序后 Cookie、缓存与历史将删除";
    }

    private void PromptInstallRuntime()
    {
        string bootstrapper = Path.Combine(AppContext.BaseDirectory, "MicrosoftEdgeWebview2Setup.exe");
        bool hasLocal = File.Exists(bootstrapper);
        var result = MessageBox.Show(this,
            "未检测到 Microsoft Edge WebView2 Runtime。\n\n" +
            "本程序使用官方 WebView2（Chromium）内核，不包含 IE，也不会用 QtWebEngine 冒充 Edge。\n" +
            (hasLocal
                ? "已随程序提供微软官方 Evergreen 安装程序，是否立即安装？安装完成后重新启动本程序即可。"
                : "是否打开微软官方下载页面？安装 Runtime 后重新启动本程序即可。"),
            "需要 WebView2 Runtime", MessageBoxButtons.YesNo, MessageBoxIcon.Warning);
        if (result != DialogResult.Yes) return;
        try
        {
            if (hasLocal)
                Process.Start(new ProcessStartInfo(bootstrapper, "/silent /install") { UseShellExecute = true });
            else
                Process.Start(new ProcessStartInfo("https://developer.microsoft.com/microsoft-edge/webview2/") { UseShellExecute = true });
        }
        catch { }
    }

    // ---------------- Tabs ----------------

    private async Task<BrowserTab> CreateTabAsync(string url, bool activate)
    {
        if (_env == null) return null;
        var page = new TabPage("新标签页") { BackColor = Theme.BgAlt, Padding = new Padding(0) };
        var web = new WebView2
        {
            Dock = DockStyle.Fill,
            DefaultBackgroundColor = Theme.BgAlt,
            Visible = true,
        };
        _content.Controls.Add(web);
        _tabs.TabPages.Add(page);

        var tab = new BrowserTab { Page = page, Web = web, Title = "新标签页" };
        _tabList.Add(tab);
        _createdTabs++;

        try
        {
            await web.EnsureCoreWebView2Async(_env);
            var core = web.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = true;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = true;
            core.Settings.IsSwipeNavigationEnabled = true;
            core.Settings.IsGeneralAutofillEnabled = true;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsPinchZoomEnabled = true;
            core.NewWindowRequested += (_, e) => { e.Handled = true; _ = CreateTabAsync(e.Uri, true); };
            core.NavigationStarting += (_, e) => { tab.Loading = true; tab.Url = e.Uri; ShowProgress(true); EmitState(); };
            core.SourceChanged += (_, _) => { tab.Url = core.Source; UpdateAddress(); AddHistory(core.Source, core.DocumentTitle); EmitState(); };
            core.DocumentTitleChanged += (_, _) => { tab.Title = string.IsNullOrWhiteSpace(core.DocumentTitle) ? HostOf(core.Source) : core.DocumentTitle; page.Text = tab.Title; UpdateTabTitles(); EmitState(); };
            core.NavigationCompleted += (_, e) =>
            {
                tab.Loading = false; ShowProgress(false);
                UpdateNavButtons();
                _status.Text = e.IsSuccess ? $"加载完成 · {HostOf(core.Source)}" : $"加载失败：{e.WebErrorStatus} · {HostOf(core.Source)}";
                EmitState();
            };
            core.HistoryChanged += (_, _) => UpdateNavButtons();
            core.DownloadStarting += (_, e) => OnDownloadStarting(e);
            core.ContextMenuRequested += (_, e) => OnContextMenuRequested(tab, e);
            core.ContainsFullScreenElementChanged += (_, _) =>
            {
                if (core.ContainsFullScreenElement) SetChromeVisible(false);
                else if (!_fullscreen) SetChromeVisible(true);
            };
            core.FaviconChanged += (_, _) => { };
            if (!string.IsNullOrWhiteSpace(url)) core.Navigate(url);
            if (activate) { _tabs.SelectedTab = page; ActivateSelectedTab(); }
            UpdateTabTitles();
            return tab;
        }
        catch (Exception ex)
        {
            _status.Text = "创建标签页失败：" + ex.Message;
            Bridge.Error("创建标签页失败：" + ex.Message);
            return tab;
        }
    }

    private void ActivateSelectedTab()
    {
        var page = _tabs.SelectedTab;
        if (page == null) return;
        var tab = _tabList.FirstOrDefault(t => t.Page == page);
        if (tab == null) return;
        foreach (var t in _tabList) t.Web.Visible = t == tab;
        tab.Web.BringToFront();
        tab.Web.Focus();
        UpdateAddress(tab.Url);
        UpdateNavButtons();
        _starBtn.Text = IsFavorite(tab.Url) ? "★" : "☆";
        _starBtn.ForeColor = IsFavorite(tab.Url) ? Theme.Accent : Theme.Text;
        EmitState();
    }

    private BrowserTab ActiveTab => _tabList.FirstOrDefault(t => t.Page == _tabs.SelectedTab);

    private void CloseTab(int index)
    {
        if (index < 0 || index >= _tabList.Count) return;
        var tab = _tabList[index];
        if (!string.IsNullOrWhiteSpace(tab.Url)) _closed.Push((tab.Url, tab.Title));
        _tabList.RemoveAt(index);
        _tabs.TabPages.Remove(tab.Page);
        try { tab.Web.Dispose(); } catch { }
        tab.Page.Dispose();
        if (_tabList.Count == 0) _ = CreateTabAsync(BingHome(), true);
        else ActivateSelectedTab();
        SaveSession();
        EmitState();
    }

    private void ReorderTabs(int from, int to)
    {
        if (from < 0 || to < 0 || from >= _tabList.Count || to >= _tabList.Count || from == to) return;
        var tab = _tabList[from];
        _tabList.RemoveAt(from);
        _tabList.Insert(to, tab);
        var page = tab.Page;
        _tabs.TabPages.Remove(page);
        _tabs.TabPages.Insert(to, page);
        _tabs.SelectedTab = page;
    }

    private int HitTab(Point p)
    {
        for (int i = 0; i < _tabs.TabCount; i++)
            if (_tabs.GetTabRect(i).Contains(p)) return i;
        return -1;
    }

    private void ShowTabMenu(Point p, int index)
    {
        var menu = new ContextMenuStrip();
        menu.Items.Add("新建标签页", null, (_, _) => _ = CreateTabAsync(BingHome(), true));
        if (index >= 0)
        {
            menu.Items.Add("关闭标签页", null, (_, _) => CloseTab(index));
            menu.Items.Add("关闭其他标签页", null, (_, _) =>
            {
                for (int i = _tabList.Count - 1; i >= 0; i--) if (i != index) CloseTab(i);
            });
        }
        var reopen = new ToolStripMenuItem("恢复最近关闭的标签页") { Enabled = _closed.Count > 0 };
        reopen.Click += (_, _) => { if (_closed.Count > 0) { var t = _closed.Pop(); _ = CreateTabAsync(t.Url, true); } };
        menu.Items.Add(reopen);
        menu.Show(_tabs, p);
    }

    private void UpdateTabTitles()
    {
        foreach (var tab in _tabList)
            tab.Page.Text = string.IsNullOrWhiteSpace(tab.Title) ? "新标签页" : tab.Title;
        _tabs.Invalidate();
    }

    // ---------------- Navigation ----------------

    private static string BingHome() => "https://cn.bing.com/?mkt=zh-CN";

    private static bool LooksLikeUrl(string text)
    {
        text = (text ?? "").Trim();
        if (text.Length == 0 || text.Contains(' ')) return false;
        if (text.StartsWith("http://") || text.StartsWith("https://") || text.StartsWith("file://") || text.StartsWith("about:")) return true;
        return System.Text.RegularExpressions.Regex.IsMatch(text, @"^(?:[\w-]+\.)+[a-zA-Z]{2,}(?::\d+)?(?:/.*)?$");
    }

    public static string NormalizeInput(string text)
    {
        text = (text ?? "").Trim();
        if (text.Length == 0) return "";
        if (LooksLikeUrl(text))
            return text.StartsWith("http") || text.StartsWith("file") || text.StartsWith("about") ? text : "https://" + text;
        return "https://cn.bing.com/search?q=" + Uri.EscapeDataString(text) + "&mkt=zh-CN";
    }

    private void Navigate(string input)
    {
        var url = NormalizeInput(input);
        if (string.IsNullOrEmpty(url)) return;
        var tab = ActiveTab;
        if (tab == null) { _ = CreateTabAsync(url, true); return; }
        try { tab.Web.CoreWebView2.Navigate(url); }
        catch (Exception ex) { _status.Text = "导航失败：" + ex.Message; }
    }

    private void GoBack()
    {
        var core = ActiveTab?.Web.CoreWebView2;
        if (core != null && core.CanGoBack) core.GoBack();
    }

    private void GoForward()
    {
        var core = ActiveTab?.Web.CoreWebView2;
        if (core != null && core.CanGoForward) core.GoForward();
    }

    private void Reload()
    {
        var core = ActiveTab?.Web.CoreWebView2;
        if (core == null) return;
        if (core.Source == null || core.Source == "about:blank") Navigate(BingHome());
        else core.Reload();
    }

    private void UpdateNavButtons()
    {
        var core = ActiveTab?.Web.CoreWebView2;
        _backBtn.Enabled = core?.CanGoBack == true;
        _forwardBtn.Enabled = core?.CanGoForward == true;
    }

    private void UpdateAddress(string url = null)
    {
        if (_address.Focused) return;
        var tab = ActiveTab;
        var text = url ?? tab?.Url ?? "";
        if (text == "about:blank") text = "";
        if (_address.Text != text) _address.Text = text;
    }

    private void ShowProgress(bool visible)
    {
        _progress.Visible = visible;
        if (visible)
        {
            _progress.Style = ProgressBarStyle.Marquee;
            _progress.MarqueeAnimationSpeed = 24;
        }
        else _progress.MarqueeAnimationSpeed = 0;
    }

    private static string HostOf(string url)
    {
        try { return new Uri(url).Host; } catch { return url ?? ""; }
    }

    // ---------------- Bridge ----------------

    private void StartBridgeReader()
    {
        _ = Task.Run(async () =>
        {
            try
            {
                string line;
                while ((line = await Console.In.ReadLineAsync()) != null)
                {
                    if (string.IsNullOrWhiteSpace(line)) continue;
                    string copy = line;
                    try { BeginInvoke(() => HandleCommand(copy)); } catch { }
                }
            }
            catch { }
        });
    }

    private async void HandleCommand(string line)
    {
        try
        {
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement;
            string cmd = root.TryGetProperty("cmd", out var c) ? c.GetString() : "";
            switch (cmd)
            {
                case "navigate":
                    Navigate(root.GetProperty("url").GetString());
                    break;
                case "extract":
                    await ExtractAsync(root.TryGetProperty("auto", out var a) && a.GetBoolean());
                    break;
                case "back": GoBack(); break;
                case "forward": GoForward(); break;
                case "reload": Reload(); break;
                case "home": Navigate(BingHome()); break;
                case "state": EmitState(); break;
                case "show_downloads": SetDownloadsVisible(true); break;
                case "shutdown":
                    Close();
                    break;
            }
        }
        catch (Exception ex) { Bridge.Error("命令执行失败：" + ex.Message); }
    }

    private void EmitState()
    {
        var tab = ActiveTab;
        Bridge.Emit(new
        {
            @event = "state",
            url = tab?.Url ?? "",
            title = tab?.Title ?? "",
            tabs = _tabList.Count,
            profile = _profile,
            incognito = _incognito,
            can_back = tab?.Web.CoreWebView2?.CanGoBack == true,
            can_forward = tab?.Web.CoreWebView2?.CanGoForward == true,
        });
    }

    // ---------------- Image extraction ----------------

    private const string ExtractJs = @"
(function () {
  const out = new Map();
  const add = (u, w, h, alt) => {
    if (!u) return;
    u = String(u).trim();
    if (!u || u.startsWith('data:') || u.startsWith('blob:') || u.startsWith('javascript:')) return;
    try { u = new URL(u, document.baseURI).href; } catch (e) { return; }
    const old = out.get(u);
    if (!old || (w || 0) * (h || 0) > (old.w || 0) * (old.h || 0))
      out.set(u, { url: u, width: w || 0, height: h || 0, alt: (alt || '').slice(0, 120) });
  };
  const set = (v) => {
    if (!v) return;
    v.split(',').forEach((part) => {
      const bits = part.trim().split(/\s+/);
      if (bits[0]) add(bits[0], parseInt(bits[1]) || 0, 0, '');
    });
  };
  document.querySelectorAll('img').forEach((img) => {
    add(img.currentSrc, img.naturalWidth, img.naturalHeight, img.alt);
    add(img.getAttribute('src'), img.naturalWidth, img.naturalHeight, img.alt);
    ['data-src','data-original','data-lazy-src','data-lazy','data-echo','data-url','data-image','data-actualsrc','data-original-src','data-hi-res-src','data-large-src'].forEach((a) => add(img.getAttribute(a), img.naturalWidth, img.naturalHeight, img.alt));
    set(img.getAttribute('srcset'));
    set(img.getAttribute('data-srcset'));
  });
  document.querySelectorAll('source').forEach((s) => { set(s.getAttribute('srcset')); add(s.getAttribute('src'), 0, 0, ''); });
  document.querySelectorAll('meta[property=""og:image""], meta[name=""twitter:image""]').forEach((m) => add(m.getAttribute('content'), 0, 0, ''));
  let n = 0;
  document.querySelectorAll('*').forEach((el) => {
    if (n++ > 5000) return;
    const bg = getComputedStyle(el).backgroundImage;
    if (bg && bg !== 'none' && bg.indexOf('url(') >= 0) {
      (bg.match(/url\((['""]?)([^'"")]+)\1\)/g) || []).forEach((m) => add(m.replace(/^url\(['""]?/, '').replace(/['""]?\)$/, ''), 0, 0, '背景图'));
    }
  });
  return JSON.stringify(Array.from(out.values()));
})()";

    private async Task ExtractAsync(bool downloadAll)
    {
        var tab = ActiveTab;
        if (tab?.Web.CoreWebView2 == null) return;
        if (string.IsNullOrWhiteSpace(tab.Url) || tab.Url.StartsWith("about:"))
        {
            _status.Text = "请先打开一个网页再提取图片";
            return;
        }
        _status.Text = "正在分析渲染后的页面图片…";
        try
        {
            string raw = await tab.Web.CoreWebView2.ExecuteScriptAsync(ExtractJs);
            string json = JsonSerializer.Deserialize<string>(raw);
            var items = JsonSerializer.Deserialize<List<ImageInfo>>(json ?? "[]") ?? new List<ImageInfo>();
            var unique = items.Where(i => i.url != null && (i.url.StartsWith("http://") || i.url.StartsWith("https://")))
                              .GroupBy(i => i.url).Select(g => g.First()).ToList();
            _extracted.Clear();
            _extracted.AddRange(unique.Select(i => i.url));
            FillThumbnails(unique, tab.Url, tab.Title);
            _imgCount.Text = $"共 {unique.Count} 张 · 勾选后发送";
            _status.Text = unique.Count == 0 ? "当前网页未发现可采集图片，可滚动加载后重试" : $"已提取 {unique.Count} 张网页图片";
            Bridge.Emit(new { @event = "images", count = unique.Count, url = tab.Url, title = tab.Title });
            if (downloadAll && unique.Count > 0)
            {
                SendUrls(unique.Select(i => i.url).ToList(), "download_all");
            }
        }
        catch (Exception ex)
        {
            _status.Text = "图片提取失败：" + ex.Message;
            Bridge.Error("图片提取失败：" + ex.Message);
        }
    }

    internal sealed class ImageInfo
    {
        public string url { get; set; }
        public int width { get; set; }
        public int height { get; set; }
        public string alt { get; set; }
    }

    private void FillThumbnails(List<ImageInfo> items, string pageUrl, string pageTitle)
    {
        _thumbs.SuspendLayout();
        foreach (Control c in _thumbs.Controls) c.Dispose();
        _thumbs.Controls.Clear();
        _selectAll.Checked = false;
        int shown = 0;
        foreach (var item in items)
        {
            if (shown++ >= 120) break;
            var card = new ImageCard(item.url, item.width, item.height, item.alt, _http);
            card.DownloadRequested += url => SendUrls(new List<string> { url }, "download_one");
            _thumbs.Controls.Add(card);
        }
        if (items.Count > 120)
        {
            var more = new Label
            {
                Text = $"仅预览前 120 张\n下载仍包含全部 {items.Count} 张",
                Width = 240, Height = 60, ForeColor = Theme.Sub, TextAlign = ContentAlignment.MiddleCenter,
            };
            _thumbs.Controls.Add(more);
        }
        _thumbs.ResumeLayout();
    }

    private void SetAllSelected(bool value)
    {
        foreach (Control c in _thumbs.Controls) if (c is ImageCard card) card.Selected = value;
    }

    private void SendSelected()
    {
        var urls = _thumbs.Controls.OfType<ImageCard>().Where(c => c.Selected).Select(c => c.Url).Distinct().ToList();
        if (urls.Count == 0)
        {
            _status.Text = "请先勾选需要下载的图片";
            return;
        }
        SendUrls(urls, "download_selected");
    }

    private void SendUrls(List<string> urls, string action)
    {
        var tab = ActiveTab;
        Bridge.Emit(new
        {
            @event = "selection",
            urls,
            action,
            page_url = tab?.Url ?? "",
            page_title = tab?.Title ?? "",
        });
        _status.Text = $"已发送 {urls.Count} 张图片到图片下载管理器";
    }

    // ---------------- Context menu ----------------

    private void OnContextMenuRequested(BrowserTab tab, CoreWebView2ContextMenuRequestedEventArgs e)
    {
        try
        {
            var env = tab.Web.CoreWebView2.Environment;
            var collect = env.CreateContextMenuItem("采集当前网页图片", null, CoreWebView2ContextMenuItemKind.Command);
            collect.CustomItemSelected += (_, _) => _ = ExtractAsync(false);
            e.MenuItems.Add(collect);

            var dlPage = env.CreateContextMenuItem("下载页面全部图片", null, CoreWebView2ContextMenuItemKind.Command);
            dlPage.CustomItemSelected += (_, _) => _ = ExtractAsync(true);
            e.MenuItems.Add(dlPage);

            var sep = env.CreateContextMenuItem("", null, CoreWebView2ContextMenuItemKind.Separator);
            e.MenuItems.Add(sep);

            var imgUrl = env.CreateContextMenuItem("下载当前图片", null, CoreWebView2ContextMenuItemKind.Command);
            imgUrl.CustomItemSelected += async (_, _) =>
            {
                var url = await CurrentImageAtAsync(tab, e.Location);
                if (!string.IsNullOrEmpty(url)) SendUrls(new List<string> { url }, "download_one");
                else _status.Text = "当前位置不是图片，或图片地址不可用";
            };
            e.MenuItems.Add(imgUrl);

            var viewUrl = env.CreateContextMenuItem("查看图片地址", null, CoreWebView2ContextMenuItemKind.Command);
            viewUrl.CustomItemSelected += async (_, _) =>
            {
                var url = await CurrentImageAtAsync(tab, e.Location);
                MessageBox.Show(this, string.IsNullOrEmpty(url) ? "当前位置没有图片" : url, "图片地址", MessageBoxButtons.OK, MessageBoxIcon.Information);
            };
            e.MenuItems.Add(viewUrl);

            var info = env.CreateContextMenuItem("查看图片信息", null, CoreWebView2ContextMenuItemKind.Command);
            info.CustomItemSelected += async (_, _) =>
            {
                var data = await CurrentImageInfoAtAsync(tab, e.Location);
                MessageBox.Show(this, data ?? "当前位置没有图片", "图片信息", MessageBoxButtons.OK, MessageBoxIcon.Information);
            };
            e.MenuItems.Add(info);

            var lib = env.CreateContextMenuItem("发送到图片资源库", null, CoreWebView2ContextMenuItemKind.Command);
            lib.CustomItemSelected += async (_, _) =>
            {
                var url = await CurrentImageAtAsync(tab, e.Location);
                if (!string.IsNullOrEmpty(url))
                {
                    Bridge.Emit(new { @event = "selection", urls = new[] { url }, action = "library", page_url = tab.Url, page_title = tab.Title });
                    _status.Text = "已发送到图片资源库队列";
                }
            };
            e.MenuItems.Add(lib);
        }
        catch { }
    }

    private async Task<string> CurrentImageAtAsync(BrowserTab tab, Point location)
    {
        try
        {
            string js = $@"(function(){{var el=document.elementFromPoint({location.X},{location.Y});if(!el)return '';var img=el.closest?el.closest('img'):null;if(!img)return '';return img.currentSrc||img.src||'';}})()";
            var raw = await tab.Web.CoreWebView2.ExecuteScriptAsync(js);
            return JsonSerializer.Deserialize<string>(raw) ?? "";
        }
        catch { return ""; }
    }

    private async Task<string> CurrentImageInfoAtAsync(BrowserTab tab, Point location)
    {
        try
        {
            string js = $@"(function(){{var el=document.elementFromPoint({location.X},{location.Y});if(!el)return '';var img=el.closest?el.closest('img'):null;if(!img)return '';return '地址：'+(img.currentSrc||img.src||'')+'\n尺寸：'+img.naturalWidth+' × '+img.naturalHeight+'\n说明：'+(img.alt||'无');}})()";
            var raw = await tab.Web.CoreWebView2.ExecuteScriptAsync(js);
            return JsonSerializer.Deserialize<string>(raw) ?? "";
        }
        catch { return null; }
    }

    // ---------------- Downloads ----------------

    private void OnDownloadStarting(CoreWebView2DownloadStartingEventArgs e)
    {
        try
        {
            string name = Path.GetFileName(e.ResultFilePath);
            if (string.IsNullOrWhiteSpace(name)) name = "download.bin";
            foreach (var ch in Path.GetInvalidFileNameChars()) name = name.Replace(ch, '_');
            string path = Path.Combine(_downloadDir, name);
            if (File.Exists(path))
            {
                string stem = Path.GetFileNameWithoutExtension(name), ext = Path.GetExtension(name);
                for (int i = 1; i < 1000; i++)
                {
                    path = Path.Combine(_downloadDir, $"{stem} ({i}){ext}");
                    if (!File.Exists(path)) break;
                }
            }
            e.ResultFilePath = path;
            e.Handled = false;
            var op = e.DownloadOperation;
            if (op != null) AddDownloadRow(op);
        }
        catch (Exception ex)
        {
            Bridge.Error("浏览器下载初始化失败：" + ex.Message);
        }
    }

    private void AddDownloadRow(CoreWebView2DownloadOperation op)
    {
        SetDownloadsVisible(true);
        var row = new DownloadRow(op, _downloadDir);
        row.CancelRequested += () => { try { op.Cancel(); } catch { } };
        row.PauseRequested += () => { try { if (op.State == CoreWebView2DownloadState.InProgress) op.Pause(); else op.Resume(); } catch { } };
        _downloadRows.Controls.Add(row);
        op.StateChanged += (_, _) =>
        {
            row.RefreshState();
            if (op.State == CoreWebView2DownloadState.Completed)
            {
                AppendDownloadHistory(new { file = op.ResultFilePath, url = op.Uri, bytes = op.TotalBytesToReceive, time = DateTime.Now });
                _status.Text = "下载完成 · " + Path.GetFileName(op.ResultFilePath);
            }
            if (op.State == CoreWebView2DownloadState.Interrupted)
                _status.Text = "下载中断 · " + op.InterruptReason;
        };
        op.BytesReceivedChanged += (_, _) => row.RefreshProgress();
        row.RefreshState();
    }

    private void ToggleDownloads() => SetDownloadsVisible(!_downloadPanel.Visible);

    private void SetDownloadsVisible(bool visible)
    {
        _downloadPanel.Visible = visible;
        var root = _downloadPanel.Parent as TableLayoutPanel;
        if (root != null) root.RowStyles[3].Height = visible ? 150 : 0;
        if (visible) _downloadPanel.BringToFront();
    }

    private void ClearCompleted()
    {
        foreach (var row in _downloadRows.Controls.OfType<DownloadRow>().Where(r => r.Completed).ToList())
        {
            _downloadRows.Controls.Remove(row);
            row.Dispose();
        }
    }

    private void AppendDownloadHistory(object record)
    {
        try
        {
            var list = ReadJson<List<object>>(Path.Combine(_profileDir, "downloads.json")) ?? new List<object>();
            list.Add(record);
            File.WriteAllText(Path.Combine(_profileDir, "downloads.json"), JsonSerializer.Serialize(list, JsonOpts));
        }
        catch { }
    }

    // ---------------- Favorites / history / session ----------------

    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };

    private List<(string Url, string Title)> ReadFavorites()
    {
        try
        {
            var rows = ReadJson<List<FavoriteRow>>(_favoritesPath) ?? new List<FavoriteRow>();
            return rows.Select(r => (r.url, r.title)).ToList();
        }
        catch { return new List<(string, string)>(); }
    }

    private bool IsFavorite(string url)
    {
        if (string.IsNullOrWhiteSpace(url)) return false;
        return ReadFavorites().Any(f => string.Equals(f.Url, url, StringComparison.OrdinalIgnoreCase));
    }

    private void ToggleFavorite()
    {
        var tab = ActiveTab;
        if (tab == null || string.IsNullOrWhiteSpace(tab.Url) || tab.Url.StartsWith("about:")) return;
        var list = ReadFavorites();
        if (list.Any(f => string.Equals(f.Url, tab.Url, StringComparison.OrdinalIgnoreCase)))
            list.RemoveAll(f => string.Equals(f.Url, tab.Url, StringComparison.OrdinalIgnoreCase));
        else
            list.Add((tab.Url, tab.Title));
        SaveFavorites(list);
        _starBtn.Text = IsFavorite(tab.Url) ? "★" : "☆";
        _starBtn.ForeColor = IsFavorite(tab.Url) ? Theme.Accent : Theme.Text;
        _status.Text = _starBtn.Text == "★" ? "已加入收藏夹" : "已取消收藏";
    }

    private void SaveFavorites(List<(string Url, string Title)> list)
    {
        try
        {
            File.WriteAllText(_favoritesPath, JsonSerializer.Serialize(
                list.Select(f => new FavoriteRow { url = f.Url, title = f.Title }).ToList(), JsonOpts));
        }
        catch { }
    }

    private void ShowFavorites()
    {
        var form = new Form
        {
            Text = "收藏夹", Width = 640, Height = 520, StartPosition = FormStartPosition.CenterParent,
            BackColor = Theme.Bg, ForeColor = Theme.Text, Font = Font,
        };
        var list = new ListBox { Dock = DockStyle.Fill, BackColor = Theme.Card, ForeColor = Theme.Text, BorderStyle = BorderStyle.None };
        foreach (var f in ReadFavorites()) list.Items.Add(f.Title + "  |  " + f.Url);
        var bottom = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 46, FlowDirection = FlowDirection.RightToLeft, BackColor = Theme.Bg };
        var open = new Button { Text = "打开", Width = 80, FlatStyle = FlatStyle.Flat, BackColor = Theme.Accent, ForeColor = Color.White };
        open.Click += (_, _) =>
        {
            var idx = list.SelectedIndex;
            var favs = ReadFavorites();
            if (idx >= 0 && idx < favs.Count) { Navigate(favs[idx].Url); form.Close(); }
        };
        var del = new Button { Text = "删除", Width = 80, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        del.Click += (_, _) =>
        {
            var idx = list.SelectedIndex;
            var favs = ReadFavorites();
            if (idx >= 0 && idx < favs.Count) { favs.RemoveAt(idx); SaveFavorites(favs); list.Items.RemoveAt(idx); }
        };
        bottom.Controls.Add(open); bottom.Controls.Add(del);
        form.Controls.Add(list); form.Controls.Add(bottom);
        form.ShowDialog(this);
    }

    private void AddHistory(string url, string title)
    {
        if (string.IsNullOrWhiteSpace(url) || url.StartsWith("about:")) return;
        try
        {
            var list = ReadJson<List<HistoryRow>>(_historyPath) ?? new List<HistoryRow>();
            if (list.Count == 0 || list[^1].url != url)
            {
                list.Add(new HistoryRow { url = url, title = title, time = DateTime.Now });
                if (list.Count > 2000) list.RemoveRange(0, list.Count - 2000);
                File.WriteAllText(_historyPath, JsonSerializer.Serialize(list, JsonOpts));
            }
        }
        catch { }
    }

    private List<string> LoadSession()
    {
        try
        {
            var rows = ReadJson<List<SessionRow>>(_sessionPath);
            return rows?.Where(r => !string.IsNullOrWhiteSpace(r.url)).Select(r => r.url).ToList() ?? new List<string>();
        }
        catch { return new List<string>(); }
    }

    private void SaveSession()
    {
        if (_restoring || _incognito) return;
        try
        {
            var rows = _tabList.Where(t => !string.IsNullOrWhiteSpace(t.Url) && !t.Url.StartsWith("about:"))
                .Select(t => new SessionRow { url = t.Url, title = t.Title }).ToList();
            File.WriteAllText(_sessionPath, JsonSerializer.Serialize(rows, JsonOpts));
        }
        catch { }
    }

    private static T ReadJson<T>(string path) where T : class
    {
        try { return File.Exists(path) ? JsonSerializer.Deserialize<T>(File.ReadAllText(path)) : null; }
        catch { return null; }
    }

    // ---------------- Profiles / settings ----------------

    private void ShowProfiles()
    {
        var form = new Form
        {
            Text = "浏览器配置文件", Width = 520, Height = 430, StartPosition = FormStartPosition.CenterParent,
            BackColor = Theme.Bg, ForeColor = Theme.Text, Font = Font, FormBorderStyle = FormBorderStyle.FixedDialog,
            MaximizeBox = false, MinimizeBox = false,
        };
        var info = new Label
        {
            Text = "每个配置文件拥有独立的 Cookie、登录状态、历史、收藏与缓存。\n密码不会写入日志。",
            Dock = DockStyle.Top, Height = 58, ForeColor = Theme.Sub, Padding = new Padding(14, 10, 14, 0),
        };
        var combo = new ComboBox { Dock = DockStyle.Top, Height = 32, DropDownStyle = ComboBoxStyle.DropDownList, BackColor = Theme.Card, ForeColor = Theme.Text, Margin = new Padding(14) };
        var names = Directory.GetDirectories(Path.Combine(_dataRoot, "profiles")).Select(Path.GetFileName).OrderBy(x => x).ToList();
        if (!names.Contains(_profile)) names.Insert(0, _profile);
        combo.Items.AddRange(names.Cast<object>().ToArray());
        combo.SelectedItem = _profile;
        var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 52, FlowDirection = FlowDirection.LeftToRight, Padding = new Padding(10), BackColor = Theme.Bg };
        var switchBtn = new Button { Text = "切换", Width = 84, FlatStyle = FlatStyle.Flat, BackColor = Theme.Accent, ForeColor = Color.White };
        var newBtn = new Button { Text = "新建", Width = 84, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        var delBtn = new Button { Text = "删除", Width = 84, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        var clearBtn = new Button { Text = "清理浏览数据", Width = 120, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        var incogBtn = new Button { Text = "隐私会话", Width = 100, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        buttons.Controls.AddRange(new Control[] { switchBtn, newBtn, delBtn, clearBtn, incogBtn });
        form.Controls.Add(buttons);
        form.Controls.Add(combo);
        form.Controls.Add(info);

        switchBtn.Click += async (_, _) =>
        {
            var name = combo.SelectedItem?.ToString();
            if (string.IsNullOrWhiteSpace(name) || name == _profile) { form.Close(); return; }
            _profile = name;
            _profileDir = Path.Combine(_dataRoot, "profiles", name);
            Directory.CreateDirectory(_profileDir);
            _incognito = false;
            await ReinitAsync();
            form.Close();
        };
        newBtn.Click += (_, _) =>
        {
            string name = Prompt.Show("新建配置文件", "名称（字母、数字、中文均可）：", "Profile" + DateTime.Now.ToString("HHmmss"), form);
            if (string.IsNullOrWhiteSpace(name)) return;
            foreach (var ch in Path.GetInvalidFileNameChars()) name = name.Replace(ch, '_');
            var dir = Path.Combine(_dataRoot, "profiles", name);
            Directory.CreateDirectory(dir);
            combo.Items.Add(name); combo.SelectedItem = name;
        };
        delBtn.Click += (_, _) =>
        {
            var name = combo.SelectedItem?.ToString();
            if (string.IsNullOrWhiteSpace(name) || name == _profile) { MessageBox.Show(form, "不能删除正在使用的配置文件。"); return; }
            if (MessageBox.Show(form, $"删除配置文件「{name}」及其浏览数据？", "确认", MessageBoxButtons.YesNo, MessageBoxIcon.Warning) != DialogResult.Yes) return;
            try { Directory.Delete(Path.Combine(_dataRoot, "profiles", name), true); combo.Items.Remove(name); } catch (Exception ex) { MessageBox.Show(form, ex.Message); }
        };
        clearBtn.Click += async (_, _) =>
        {
            try
            {
                var core = ActiveTab?.Web.CoreWebView2;
                if (core != null) await core.Profile.ClearBrowsingDataAsync();
                _status.Text = "已清理当前配置文件的浏览数据";
            }
            catch (Exception ex) { MessageBox.Show(form, "清理失败：" + ex.Message); }
        };
        incogBtn.Click += async (_, _) =>
        {
            EnterIncognito(start: false);
            _incognito = true;
            await ReinitAsync();
            form.Close();
        };
        form.ShowDialog(this);
    }

    private async Task ReinitAsync()
    {
        foreach (var tab in _tabList.ToList())
        {
            try { tab.Web.Dispose(); } catch { }
            tab.Page.Dispose();
        }
        _tabList.Clear();
        _tabs.TabPages.Clear();
        _extracted.Clear();
        try { _env = null; } catch { }
        await CreateEnvironmentAsync();
        await CreateTabAsync(_startUrl, true);
        _status.Text = _incognito ? "隐私会话已开启 · 关闭程序后清除数据" : "已切换配置文件：" + _profile;
        Bridge.Emit(new { @event = "profile", profile = _profile, incognito = _incognito });
    }

    private void ShowSettings()
    {
        if (_settingsOpen) return;
        _settingsOpen = true;
        var form = new Form
        {
            Text = "浏览器设置", Width = 620, Height = 500, StartPosition = FormStartPosition.CenterParent,
            BackColor = Theme.Bg, ForeColor = Theme.Text, Font = Font,
        };
        var tabs = new TabControl { Dock = DockStyle.Fill };
        var general = new TabPage("常规") { BackColor = Theme.Bg, ForeColor = Theme.Text, Padding = new Padding(16) };
        var g = new FlowLayoutPanel { Dock = DockStyle.Fill, FlowDirection = FlowDirection.TopDown, WrapContents = false, BackColor = Theme.Bg };
        g.Controls.Add(new Label { Text = "内核：Microsoft Edge WebView2（Chromium）", AutoSize = true, ForeColor = Theme.Text });
        g.Controls.Add(new Label { Text = "运行时：Evergreen Runtime（官方自动更新）", AutoSize = true, ForeColor = Theme.Sub });
        g.Controls.Add(new Label { Text = "下载目录：" + _downloadDir, AutoSize = true, ForeColor = Theme.Sub });
        g.Controls.Add(new Label { Text = "配置文件目录：" + _profileDir, AutoSize = true, ForeColor = Theme.Sub });
        var openDownload = new Button { Text = "打开下载目录", Width = 140, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        openDownload.Click += (_, _) => OpenFolder(_downloadDir);
        var openProfile = new Button { Text = "打开配置文件目录", Width = 160, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        openProfile.Click += (_, _) => OpenFolder(_profileDir);
        var manage = new Button { Text = "管理配置文件", Width = 140, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        manage.Click += (_, _) => { form.Close(); ShowProfiles(); };
        var clear = new Button { Text = "清理浏览数据", Width = 140, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        clear.Click += async (_, _) =>
        {
            try
            {
                var core = ActiveTab?.Web.CoreWebView2;
                if (core != null) await core.Profile.ClearBrowsingDataAsync();
                MessageBox.Show(form, "已清理 Cookie、缓存与浏览历史。");
            }
            catch (Exception ex) { MessageBox.Show(form, ex.Message); }
        };
        g.Controls.Add(openDownload); g.Controls.Add(openProfile); g.Controls.Add(manage); g.Controls.Add(clear);
        general.Controls.Add(g);
        tabs.TabPages.Add(general);
        form.Controls.Add(tabs);
        form.FormClosed += (_, _) => _settingsOpen = false;
        form.ShowDialog(this);
    }

    private static void OpenFolder(string path)
    {
        try
        {
            Directory.CreateDirectory(path);
            Process.Start(new ProcessStartInfo("explorer.exe", $"\"{path}\"") { UseShellExecute = true });
        }
        catch { }
    }

    // ---------------- Chrome / fullscreen / keyboard ----------------

    private void ToggleFullscreen()
    {
        _fullscreen = !_fullscreen;
        SetChromeVisible(!_fullscreen);
        FormBorderStyle = _fullscreen || _parent == IntPtr.Zero ? FormBorderStyle.None : FormBorderStyle.None;
    }

    private void SetChromeVisible(bool visible)
    {
        _topPanel.Visible = visible;
        _toolbar.Visible = visible;
        _downloadPanel.Visible = visible && _downloadPanel.Visible;
        _status.Parent.Visible = visible;
        _rightPanel.Visible = visible && _rightPanel.Visible;
        if (visible && _rightPanel.Visible)
            _split.SplitterDistance = Math.Max(520, _split.Width - 310);
    }

    private void ToggleRightPanel(bool visible)
    {
        _rightPanel.Visible = visible;
        if (visible) _split.SplitterDistance = Math.Max(520, _split.Width - 310);
    }

    private void OnKeyDown(object sender, KeyEventArgs e)
    {
        if (e.KeyCode == Keys.F11) { ToggleFullscreen(); e.Handled = true; }
        if (e.KeyCode == Keys.Escape && _fullscreen) { ToggleFullscreen(); e.Handled = true; }
        if (e.Control && e.KeyCode == Keys.T) { _ = CreateTabAsync(BingHome(), true); e.Handled = true; }
        if (e.Control && e.KeyCode == Keys.W) { CloseTab(_tabs.SelectedIndex); e.Handled = true; }
        if (e.Control && e.Shift && e.KeyCode == Keys.T)
        {
            if (_closed.Count > 0) { var t = _closed.Pop(); _ = CreateTabAsync(t.Url, true); }
            e.Handled = true;
        }
        if (e.Control && e.KeyCode == Keys.L) { _address.Focus(); _address.SelectAll(); e.Handled = true; }
        if (e.Alt && e.KeyCode == Keys.Left) { GoBack(); e.Handled = true; }
        if (e.Alt && e.KeyCode == Keys.Right) { GoForward(); e.Handled = true; }
        if (e.KeyCode == Keys.F5) { Reload(); e.Handled = true; }
    }

    // ---------------- Parent embedding ----------------

    private void AttachToParent()
    {
        int style = GetWindowLong(Handle, GWL_STYLE);
        style &= ~(WS_CAPTION | WS_THICKFRAME | WS_POPUP);
        style |= WS_CHILD | WS_VISIBLE;
        SetWindowLong(Handle, GWL_STYLE, style);
        int ex = GetWindowLong(Handle, GWL_EXSTYLE);
        ex &= ~WS_EX_APPWINDOW;
        ex |= WS_EX_TOOLWINDOW;
        SetWindowLong(Handle, GWL_EXSTYLE, ex);
        SetParent(Handle, _parent);
        GetClientRect(_parent, out var rc);
        SetWindowPos(Handle, IntPtr.Zero, 0, 0, Math.Max(rc.Width, 200), Math.Max(rc.Height, 200),
            SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_NOZORDER | SWP_NOACTIVATE);
    }

    private void FollowParent()
    {
        if (_parent == IntPtr.Zero || !IsWindow(_parent)) { Close(); return; }
        if (!GetClientRect(_parent, out var rc) || rc.Width <= 0 || rc.Height <= 0) return;
        if (Bounds.Width != rc.Width || Bounds.Height != rc.Height || Left != 0 || Top != 0)
            SetBounds(0, 0, rc.Width, rc.Height);
    }

    private void CleanupIncognito()
    {
        if (!_incognitoTemp) return;
        try
        {
            foreach (var tab in _tabList) { try { tab.Web.Dispose(); } catch { } }
            _env = null;
            System.Threading.Thread.Sleep(120);
            Directory.Delete(_profileDir, true);
        }
        catch { }
    }

    // ---------------- Helpers ----------------

    private sealed class FavoriteRow { public string url { get; set; } public string title { get; set; } }
    private sealed class HistoryRow { public string url { get; set; } public string title { get; set; } public DateTime time { get; set; } }
    private sealed class SessionRow { public string url { get; set; } public string title { get; set; } }
}

internal sealed class TabStrip : TabControl
{
    public event Action<int> CloseRequested;
    public event Action<int, int> Reordered;
    private int _dragFrom = -1;
    private Point _dragStart;

    public TabStrip()
    {
        DrawMode = TabDrawMode.OwnerDrawFixed;
        ItemSize = new Size(200, 34);
        SizeMode = TabSizeMode.Fixed;
        Appearance = TabAppearance.Normal;
        Padding = new Point(0, 0);
        Font = new Font("Microsoft YaHei UI", 9f);
        SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint, true);
    }

    protected override void OnDrawItem(DrawItemEventArgs e)
    {
        var g = e.Graphics;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        var rect = GetTabRect(e.Index);
        rect.Inflate(-1, -2);
        bool selected = SelectedIndex == e.Index;
        using var path = Rounded(rect, 7);
        using var fill = new SolidBrush(selected ? Theme.Card : (e.State.HasFlag(DrawItemState.HotLight) ? Theme.CardHover : Color.Transparent));
        g.FillPath(fill, path);
        if (selected)
        {
            using var accent = new SolidBrush(Theme.Accent);
            g.FillRectangle(accent, rect.X + 10, rect.Bottom - 2, Math.Max(18, rect.Width - 20), 2);
        }
        string text = TabPages[e.Index].Text;
        if (text.Length > 18) text = text.Substring(0, 18) + "…";
        using var fg = new SolidBrush(selected ? Theme.Text : Theme.Sub);
        var textRect = new Rectangle(rect.X + 10, rect.Y, rect.Width - 36, rect.Height);
        TextRenderer.DrawText(g, text, Font, textRect, fg.Color, TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis | TextFormatFlags.NoPrefix);
        var close = CloseRect(rect);
        using var pen = new Pen(selected ? Theme.Sub : Theme.BorderLight, 1.4f);
        g.DrawLine(pen, close.Left + 5, close.Top + 5, close.Right - 5, close.Bottom - 5);
        g.DrawLine(pen, close.Right - 5, close.Top + 5, close.Left + 5, close.Bottom - 5);
    }

    private static Rectangle CloseRect(Rectangle tab) => new(tab.Right - 24, tab.Top + (tab.Height - 18) / 2, 18, 18);

    protected override void OnMouseDown(MouseEventArgs e)
    {
        base.OnMouseDown(e);
        if (e.Button == MouseButtons.Left)
        {
            _dragStart = e.Location;
            for (int i = 0; i < TabCount; i++)
            {
                if (CloseRect(GetTabRect(i)).Contains(e.Location))
                {
                    CloseRequested?.Invoke(i);
                    return;
                }
            }
            _dragFrom = Hit(e.Location);
        }
    }

    protected override void OnMouseMove(MouseEventArgs e)
    {
        base.OnMouseMove(e);
        if (e.Button != MouseButtons.Left || _dragFrom < 0) return;
        if (Math.Abs(e.X - _dragStart.X) < 12) return;
        int to = Hit(e.Location);
        if (to >= 0 && to != _dragFrom)
        {
            Reordered?.Invoke(_dragFrom, to);
            _dragFrom = to;
            _dragStart = e.Location;
        }
    }

    protected override void OnMouseUp(MouseEventArgs e)
    {
        base.OnMouseUp(e);
        _dragFrom = -1;
    }

    private int Hit(Point p)
    {
        for (int i = 0; i < TabCount; i++) if (GetTabRect(i).Contains(p)) return i;
        return -1;
    }

    private static GraphicsPath Rounded(Rectangle r, int radius)
    {
        var path = new GraphicsPath();
        int d = radius * 2;
        path.AddArc(r.X, r.Y, d, d, 180, 90);
        path.AddArc(r.Right - d - 1, r.Y, d, d, 270, 90);
        path.AddArc(r.Right - d - 1, r.Bottom - d - 1, d, d, 0, 90);
        path.AddArc(r.X, r.Bottom - d - 1, d, d, 90, 90);
        path.CloseFigure();
        return path;
    }
}

internal sealed class ImageCard : UserControl
{
    public string Url { get; }
    public event Action<string> DownloadRequested;
    private readonly CheckBox _check;
    private readonly PictureBox _pic;
    private readonly Label _label;

    public bool Selected { get => _check.Checked; set => _check.Checked = value; }

    public ImageCard(string url, int width, int height, string alt, HttpClient http)
    {
        Url = url;
        Width = 132; Height = 138; Margin = new Padding(4);
        BackColor = Theme.Card;
        var border = new Panel { Dock = DockStyle.Fill, BackColor = Theme.Card, Padding = new Padding(5) };
        Controls.Add(border);
        _check = new CheckBox { Dock = DockStyle.Top, Height = 22, Text = width > 0 ? $"{width}×{height}" : "图片", ForeColor = Theme.Sub, Font = new Font("Microsoft YaHei UI", 7.5f) };
        _pic = new PictureBox { Dock = DockStyle.Fill, SizeMode = PictureBoxSizeMode.Zoom, BackColor = Theme.Panel, Cursor = Cursors.Hand };
        _pic.DoubleClick += (_, _) => DownloadRequested?.Invoke(Url);
        _label = new Label { Dock = DockStyle.Bottom, Height = 18, Text = string.IsNullOrWhiteSpace(alt) ? "双击下载" : alt, ForeColor = Theme.Sub, Font = new Font("Microsoft YaHei UI", 7.5f), AutoEllipsis = true };
        border.Controls.Add(_pic);
        border.Controls.Add(_label);
        border.Controls.Add(_check);
        _ = LoadAsync(http);
    }

    private async Task LoadAsync(HttpClient http)
    {
        try
        {
            using var resp = await http.GetAsync(Url, HttpCompletionOption.ResponseHeadersRead);
            if (!resp.IsSuccessStatusCode) return;
            var bytes = await resp.Content.ReadAsByteArrayAsync();
            if (bytes.Length > 8 * 1024 * 1024) return;
            using var ms = new MemoryStream(bytes);
            using var img = Image.FromStream(ms);
            _pic.Image = new Bitmap(img, new Size(120, 88));
        }
        catch { }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing) _pic.Image?.Dispose();
        base.Dispose(disposing);
    }
}

internal sealed class DownloadRow : UserControl
{
    private readonly CoreWebView2DownloadOperation _op;
    private readonly Label _name;
    private readonly Label _state;
    private readonly ProgressBar _bar;
    private readonly Button _pause;
    private long _lastBytes;
    private DateTime _lastTick = DateTime.UtcNow;
    private double _speed;
    private string _progressText = "准备下载";
    public bool Completed => _op.State == CoreWebView2DownloadState.Completed;
    public event Action CancelRequested;
    public event Action PauseRequested;

    public DownloadRow(CoreWebView2DownloadOperation op, string dir)
    {
        _op = op;
        Width = 860; Height = 30; Margin = new Padding(0, 2, 0, 2);
        BackColor = Theme.BgAlt;
        _name = new Label { Dock = DockStyle.Left, Width = 280, Text = Path.GetFileName(op.ResultFilePath), ForeColor = Theme.Text, TextAlign = ContentAlignment.MiddleLeft, AutoEllipsis = true };
        _state = new Label { Dock = DockStyle.Left, Width = 210, Text = "准备下载", ForeColor = Theme.Sub, TextAlign = ContentAlignment.MiddleLeft };
        _bar = new ProgressBar { Dock = DockStyle.Left, Width = 150, Height = 12, Style = ProgressBarStyle.Continuous, Maximum = 100 };
        _pause = new Button { Text = "暂停", Dock = DockStyle.Right, Width = 52, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        _pause.Click += (_, _) => PauseRequested?.Invoke();
        var cancel = new Button { Text = "取消", Dock = DockStyle.Right, Width = 52, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        cancel.Click += (_, _) => CancelRequested?.Invoke();
        var open = new Button { Text = "打开", Dock = DockStyle.Right, Width = 52, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        open.Click += (_, _) => { try { Process.Start(new ProcessStartInfo("explorer.exe", $"/select,\"{op.ResultFilePath}\"") { UseShellExecute = true }); } catch { } };
        Controls.Add(_state); Controls.Add(_bar); Controls.Add(_name);
        Controls.Add(_pause); Controls.Add(cancel); Controls.Add(open);
    }

    public void RefreshProgress()
    {
        try
        {
            long total = (long)(_op.TotalBytesToReceive ?? 0);
            long got = _op.BytesReceived;
            var now = DateTime.UtcNow;
            double seconds = (now - _lastTick).TotalSeconds;
            if (seconds >= 0.35)
            {
                double instant = Math.Max(0, got - _lastBytes) / seconds;
                _speed = _speed <= 0 ? instant : _speed * 0.6 + instant * 0.4;
                _lastBytes = got;
                _lastTick = now;
            }
            if (_op.State != CoreWebView2DownloadState.InProgress) _speed = 0;
            if (total > 0) _bar.Value = (int)Math.Min(100, got * 100 / total);
            string size = total > 0
                ? $"{got / 1024.0 / 1024.0:F1} / {total / 1024.0 / 1024.0:F1} MB"
                : $"{got / 1024.0:F0} KB";
            _state.Text = $"{size} · {FormatSpeed(_speed)}";
            _progressText = _state.Text;
        }
        catch { }
    }

    private static string FormatSpeed(double bytesPerSecond)
    {
        if (bytesPerSecond < 1024) return $"{bytesPerSecond:F0} B/s";
        if (bytesPerSecond < 1024 * 1024) return $"{bytesPerSecond / 1024.0:F0} KB/s";
        return $"{bytesPerSecond / 1024.0 / 1024.0:F1} MB/s";
    }

    public void RefreshState()
    {        try
        {
            _state.Text = _op.State switch
            {
                CoreWebView2DownloadState.InProgress => _progressText,
                CoreWebView2DownloadState.Interrupted => "已中断",
                CoreWebView2DownloadState.Completed => "已完成",
                _ => "等待中",
            };
            _pause.Text = _op.State == CoreWebView2DownloadState.InProgress ? "暂停" : "继续";
            _pause.Enabled = _op.State != CoreWebView2DownloadState.Completed;
        }
        catch { }
    }
}

internal sealed class AccentButton : Button
{
    public AccentButton()
    {
        FlatStyle = FlatStyle.Flat;
        FlatAppearance.BorderSize = 0;
        UseVisualStyleBackColor = false;
        BackColor = Theme.Accent;
        ForeColor = Color.White;
        Cursor = Cursors.Hand;
        SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true);
    }

    protected override void OnPaint(PaintEventArgs e)
    {
        e.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
        var rect = new Rectangle(0, 0, Width - 1, Height - 1);
        using var path = new GraphicsPath();
        int d = 14;
        path.AddArc(rect.X, rect.Y, d, d, 180, 90);
        path.AddArc(rect.Right - d, rect.Y, d, d, 270, 90);
        path.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0, 90);
        path.AddArc(rect.X, rect.Bottom - d, d, d, 90, 90);
        path.CloseFigure();
        using var brush = new SolidBrush(Enabled ? BackColor : Theme.Accent);
        e.Graphics.FillPath(brush, path);
        TextRenderer.DrawText(e.Graphics, Text, Font, rect, ForeColor,
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
    }
}

internal static class Prompt
{
    public static string Show(string title, string label, string value, IWin32Window owner)
    {
        using var form = new Form
        {
            Text = title, Width = 420, Height = 160, StartPosition = FormStartPosition.CenterParent,
            FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false,
            BackColor = Theme.Bg, ForeColor = Theme.Text, Font = new Font("Microsoft YaHei UI", 9.5f),
        };
        var lbl = new Label { Text = label, Left = 14, Top = 14, Width = 380, ForeColor = Theme.Sub };
        var box = new TextBox { Left = 14, Top = 42, Width = 376, Text = value, BackColor = Theme.Card, ForeColor = Theme.Text, BorderStyle = BorderStyle.FixedSingle };
        var ok = new Button { Text = "确定", DialogResult = DialogResult.OK, Left = 230, Top = 82, Width = 76, FlatStyle = FlatStyle.Flat, BackColor = Theme.Accent, ForeColor = Color.White };
        var cancel = new Button { Text = "取消", DialogResult = DialogResult.Cancel, Left = 314, Top = 82, Width = 76, FlatStyle = FlatStyle.Flat, BackColor = Theme.Card, ForeColor = Theme.Text };
        form.Controls.AddRange(new Control[] { lbl, box, ok, cancel });
        form.AcceptButton = ok; form.CancelButton = cancel;
        return form.ShowDialog(owner) == DialogResult.OK ? box.Text.Trim() : null;
    }
}
