using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

namespace EdgeShellHost;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        string parent = Arg(args, "--parent-hwnd");
        string url = Arg(args, "--url") ?? "https://cn.bing.com/?mkt=zh-CN";
        string portText = Arg(args, "--debug-port");
        int port = int.TryParse(portText, out var p) ? p : 0;
        string dataDir = Arg(args, "--data-dir") ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "WebImageCrawler", "edge-shell");
        Directory.CreateDirectory(dataDir);

        ApplicationConfiguration.Initialize();
        using var form = new ShellForm(long.TryParse(parent, out var hwnd) ? (IntPtr)hwnd : IntPtr.Zero, url, dataDir, port);
        Application.Run(form);
    }

    private static string Arg(string[] args, string name)
    {
        for (int i = 0; i < args.Length - 1; i++)
            if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
                return args[i + 1];
        return null;
    }
}

internal sealed class ShellForm : Form
{
    private readonly IntPtr _parent;
    private readonly string _url;
    private readonly string _dataDir;
    private readonly int _debugPort;
    private readonly Panel _panel = new() { Dock = DockStyle.Fill, BackColor = Color.FromArgb(18, 20, 24) };
    private Process _edge;
    private IntPtr _edgeHwnd = IntPtr.Zero;
    private readonly System.Windows.Forms.Timer _watch = new() { Interval = 250 };
    private DateTime _startedAt = DateTime.UtcNow;

    [DllImport("user32.dll", SetLastError = true)]
    private static extern IntPtr SetParent(IntPtr child, IntPtr parent);
    [DllImport("user32.dll", SetLastError = true)]
    private static extern int GetWindowLong(IntPtr hWnd, int index);
    [DllImport("user32.dll", SetLastError = true)]
    private static extern int SetWindowLong(IntPtr hWnd, int index, int value);
    [DllImport("user32.dll")]
    private static extern bool SetWindowPos(IntPtr hWnd, IntPtr after, int x, int y, int cx, int cy, uint flags);
    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int cmd);
    [DllImport("user32.dll")]
    private static extern bool IsWindow(IntPtr hWnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetClassName(IntPtr hWnd, StringBuilder text, int count);
    [DllImport("user32.dll")]
    private static extern IntPtr GetWindow(IntPtr hWnd, uint cmd);

    private const int GWL_STYLE = -16;
    private const int GWL_EXSTYLE = -20;
    private const int WS_CHILD = 0x40000000;
    private const int WS_VISIBLE = 0x10000000;
    private const int WS_CAPTION = 0x00C00000;
    private const int WS_THICKFRAME = 0x00040000;
    private const int WS_POPUP = unchecked((int)0x80000000);
    private const int WS_EX_APPWINDOW = 0x00040000;
    private const int WS_EX_TOOLWINDOW = 0x00000080;
    private const uint SWP_FRAMECHANGED = 0x0020;
    private const uint SWP_SHOWWINDOW = 0x0040;
    private const uint SWP_NOZORDER = 0x0004;
    private const uint SWP_NOACTIVATE = 0x0010;
    private const uint GW_CHILD = 5;

    public ShellForm(IntPtr parent, string url, string dataDir, int debugPort)
    {
        _parent = parent;
        _url = url;
        _dataDir = dataDir;
        _debugPort = debugPort;

        Text = "Web 图片爬虫管理器 · 完整 Edge";
        BackColor = Color.FromArgb(18, 20, 24);
        StartPosition = FormStartPosition.Manual;
        Bounds = new Rectangle(80, 80, 1200, 800);
        FormBorderStyle = parent == IntPtr.Zero ? FormBorderStyle.Sizable : FormBorderStyle.None;
        if (parent != IntPtr.Zero)
        {
            ShowInTaskbar = false;
            Bounds = new Rectangle(-32000, -32000, 1200, 800);
        }
        Controls.Add(_panel);

        Shown += (_, _) =>
        {
            if (parent != IntPtr.Zero) AttachToParent();
            LaunchEdge();
            _watch.Start();
        };
        _watch.Tick += (_, _) => Heartbeat();
        FormClosing += (_, _) => KillEdge();
    }

    private static IntPtr FindEdgeWindow(int pid)
    {
        IntPtr found = IntPtr.Zero;
        EnumWindows((h, _) =>
        {
            GetWindowThreadProcessId(h, out var p);
            if (p != pid) return true;
            var cls = new StringBuilder(256);
            GetClassName(h, cls, cls.Capacity);
            if (cls.ToString() == "Chrome_WidgetWin_1")
            {
                found = h;
                return false;
            }
            return true;
        }, IntPtr.Zero);
        return found;
    }

    private void LaunchEdge()
    {
        var edge = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
            "Microsoft", "Edge", "Application", "msedge.exe");
        if (!File.Exists(edge)) edge = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
            "Microsoft", "Edge", "Application", "msedge.exe");

        var extra = _debugPort > 0
            ? $"--remote-debugging-port={_debugPort} --remote-allow-origins=* "
            : "";
        var embedWindow = _parent != IntPtr.Zero ? "--window-position=-32000,-32000 " : "";
        var psi = new ProcessStartInfo(edge)
        {
            UseShellExecute = false,
            Arguments = $"--user-data-dir=\"{_dataDir}\" {extra}{embedWindow}--disable-sync " +
                        $"--no-first-run --no-default-browser-check " +
                        $"--disable-features=CalculateNativeWinOcclusion,WebContentsOcclusion,msEdgeSyncPromo " +
                        $"--disable-backgrounding-occluded-windows --disable-renderer-backgrounding " +
                        $"--new-window \"{_url}\""
        };
        _edge = Process.Start(psi);
        _startedAt = DateTime.UtcNow;
    }

    private void Heartbeat()
    {
        if (_parent != IntPtr.Zero && !IsWindow(_parent))
        {
            Close();
            return;
        }
        if (_parent != IntPtr.Zero) FollowParent();
        if (_edge == null || _edge.HasExited)
        {
            if (_edge != null && _edge.HasExited) Close();
            return;
        }
        if (_edgeHwnd == IntPtr.Zero || !IsWindow(_edgeHwnd))
        {
            if ((DateTime.UtcNow - _startedAt).TotalSeconds > 30) { Close(); return; }
            _edgeHwnd = FindEdgeWindow(_edge.Id);
            if (_edgeHwnd == IntPtr.Zero) return;
            Embed();
        }
        ResizeEdge();
    }

    private void FollowParent()
    {
        if (!GetClientRect(_parent, out var rc)) return;
        if (rc.Width <= 0 || rc.Height <= 0) return;
        if (Bounds.Width != rc.Width || Bounds.Height != rc.Height || Left != 0 || Top != 0)
            SetBounds(0, 0, rc.Width, rc.Height);
    }

    private void Embed()
    {
        int style = GetWindowLong(_edgeHwnd, GWL_STYLE);
        style &= ~(WS_CAPTION | WS_THICKFRAME | WS_POPUP);
        style |= WS_CHILD | WS_VISIBLE;
        SetWindowLong(_edgeHwnd, GWL_STYLE, style);
        int ex = GetWindowLong(_edgeHwnd, GWL_EXSTYLE);
        ex &= ~WS_EX_APPWINDOW;
        ex |= WS_EX_TOOLWINDOW;
        SetWindowLong(_edgeHwnd, GWL_EXSTYLE, ex);
        SetParent(_edgeHwnd, _panel.Handle);
        SetWindowPos(_edgeHwnd, IntPtr.Zero, 0, 0, _panel.ClientSize.Width, _panel.ClientSize.Height,
            SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_NOZORDER | SWP_NOACTIVATE);
        ShowWindow(_edgeHwnd, 5);
    }

    private void ResizeEdge()
    {
        if (_edgeHwnd == IntPtr.Zero || !IsWindow(_edgeHwnd)) return;
        GetClientRect(_panel.Handle, out var rc);
        if (rc.Width <= 0 || rc.Height <= 0) return;
        SetWindowPos(_edgeHwnd, IntPtr.Zero, 0, 0, rc.Right, rc.Bottom,
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW);
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT
    {
        public int Left, Top, Right, Bottom;
        public int Width => Right - Left;
        public int Height => Bottom - Top;
    }

    [DllImport("user32.dll")]
    private static extern bool GetClientRect(IntPtr hWnd, out RECT rc);

    [DllImport("user32.dll")]
    private static extern bool EnumWindows(EnumProc proc, IntPtr param);
    private delegate bool EnumProc(IntPtr hWnd, IntPtr param);
    [DllImport("user32.dll")]
    private static extern int GetWindowThreadProcessId(IntPtr hWnd, out int pid);

    private void AttachToParent()
    {
        int style = GetWindowLong(Handle, GWL_STYLE);
        style &= ~(WS_CAPTION | WS_THICKFRAME | WS_POPUP);
        style |= WS_CHILD | WS_VISIBLE;
        SetWindowLong(Handle, GWL_STYLE, style);
        SetParent(Handle, _parent);
        GetClientRect(_parent, out var rc);
        int w = Math.Max(rc.Width, 200);
        int h = Math.Max(rc.Height, 200);
        SetWindowPos(Handle, IntPtr.Zero, 0, 0, w, h,
            SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_NOZORDER | SWP_NOACTIVATE);
    }

    private void KillEdge()
    {
        _watch.Stop();
        try { if (_edge is { HasExited: false }) _edge.Kill(true); } catch { }
    }
}
