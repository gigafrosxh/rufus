using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;

static class WindowActions
{
    [StructLayout(LayoutKind.Sequential)]
    struct Rect { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    struct MouseInput
    {
        public int X, Y;
        public uint Data, Flags, Time;
        public UIntPtr Extra;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct KeyboardInput
    {
        public ushort Key, Scan;
        public uint Flags, Time;
        public UIntPtr Extra;
    }

    [StructLayout(LayoutKind.Explicit)]
    struct InputData
    {
        [FieldOffset(0)] public MouseInput Mouse;
        [FieldOffset(0)] public KeyboardInput Keyboard;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Input { public uint Type; public InputData Data; }

    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
    [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr window);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr window, int command);
    [DllImport("user32.dll")] static extern uint SendInput(uint count, Input[] input, int size);
    [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr window, int attribute, out Rect bounds, int size);

    public static string Match(string request)
    {
        string normalized = request.Trim().TrimEnd('.', '!', '?').ToLowerInvariant();
        switch (normalized)
        {
            case "vollbild":
            case "vollbild bitte":
            case "einmal vollbild bitte":
            case "vollbild an": return "vollbild";
            case "vollbild aus":
            case "vollbild beenden":
            case "fenstermodus": return "fenstermodus";
            case "maximieren":
            case "fenster maximieren": return "maximieren";
            case "minimieren":
            case "fenster minimieren": return "minimieren";
            default: return null;
        }
    }

    public static async Task<string> Execute(string action)
    {
        if (action != "vollbild" && action != "fenstermodus" &&
            action != "maximieren" && action != "minimieren")
            return "Diese Fensteraktion ist nicht verfügbar.";

        IntPtr window = GetForegroundWindow();
        uint owner;
        if (window == IntPtr.Zero || GetWindowThreadProcessId(window, out owner) == 0 ||
            owner == (uint)Process.GetCurrentProcess().Id)
            return "Ich finde kein aktives Zielfenster. Bring das gewünschte Fenster nach vorne.";

        string processName;
        try
        {
            using (var app = Process.GetProcessById((int)owner))
                processName = app.ProcessName.ToLowerInvariant();
        }
        catch (ArgumentException) { return "Das aktive Fenster wurde geschlossen."; }

        if (processName == "explorer" || processName == "searchhost" || processName == "startmenuexperiencehost")
            return "Bring zuerst das gewünschte Fenster nach vorne.";

        if (action == "maximieren" || action == "minimieren")
        {
            bool maximize = action == "maximieren";
            ShowWindowAsync(window, maximize ? 3 : 6);
            await Task.Delay(350);
            if (maximize ? IsZoomed(window) : IsIconic(window))
                return maximize ? "Das Fenster ist maximiert." : "Das Fenster ist minimiert.";
            return "Windows hat die Änderung des Fensters nicht bestätigt.";
        }

        switch (processName)
        {
            case "opera":
            case "chrome":
            case "msedge":
            case "firefox":
            case "brave":
            case "vivaldi":
                break;
            default:
                return "Vollbild ist hier für das aktive Browserfenster verfügbar. Für andere Fenster kannst du „maximieren“ sagen.";
        }

        bool wantFullscreen = action == "vollbild";
        if (CoversScreen(window) == wantFullscreen)
            return wantFullscreen ? "Der Browser ist bereits im Vollbild." : "Der Browser ist bereits im Fenstermodus.";
        if (GetForegroundWindow() != window)
            return "Das aktive Fenster hat gewechselt. Sag den Befehl bitte noch einmal.";

        var keys = new[]
        {
            new Input { Type = 1, Data = new InputData { Keyboard = new KeyboardInput { Key = 0x7a } } },
            new Input { Type = 1, Data = new InputData { Keyboard = new KeyboardInput { Key = 0x7a, Flags = 2 } } },
        };
        if (SendInput((uint)keys.Length, keys, Marshal.SizeOf(typeof(Input))) != keys.Length)
            return "Windows hat die Vollbild-Taste nicht angenommen.";
        for (int attempt = 0; attempt < 8; attempt++)
        {
            await Task.Delay(100);
            if (CoversScreen(window) == wantFullscreen)
                return wantFullscreen ? "Der Browser ist jetzt im Vollbild." : "Der Browser ist jetzt im Fenstermodus.";
        }
        return "Der Browser hat den Wechsel des Ansichtsmodus nicht bestätigt.";
    }

    static bool CoversScreen(IntPtr window)
    {
        Rect bounds;
        if (DwmGetWindowAttribute(window, 9, out bounds, Marshal.SizeOf(typeof(Rect))) != 0)
            return false;
        // DWM bounds are in physical pixels. Test against the screen in the same DPI context.
        var monitor = Screen.FromHandle(window).Bounds;
        const int edgeTolerance = 2;
        return Math.Abs(bounds.Left - monitor.Left) <= edgeTolerance &&
            Math.Abs(bounds.Top - monitor.Top) <= edgeTolerance &&
            Math.Abs(bounds.Right - monitor.Right) <= edgeTolerance &&
            Math.Abs(bounds.Bottom - monitor.Bottom) <= edgeTolerance;
    }
}
