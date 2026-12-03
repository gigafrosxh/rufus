using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

sealed class InputDevice
{
    const uint InterfaceSize = 0x080d;
    const uint InterfaceName = 0x080c;
    const uint PreferredInput = 0x2015;
    public uint Number;
    public string Id;
    public string Name;
    public override string ToString() { return Name; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct Capabilities
    {
        public ushort Manufacturer, Product;
        public uint Version;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
        public string Name;
        public uint Formats;
        public ushort Channels, Reserved;
    }

    [DllImport("winmm.dll")]
    static extern uint waveInGetNumDevs();
    [DllImport("winmm.dll", CharSet = CharSet.Unicode)]
    static extern uint waveInGetDevCapsW(UIntPtr number, out Capabilities caps, uint size);
    [DllImport("winmm.dll")]
    static extern uint waveInMessage(IntPtr device, uint message, IntPtr value, IntPtr size);

    public static List<InputDevice> List()
    {
        var devices = new List<InputDevice>();
        uint count = waveInGetNumDevs();
        for (uint number = 0; number < count; number++)
        {
            Capabilities caps;
            if (waveInGetDevCapsW(new UIntPtr(number), out caps, (uint)Marshal.SizeOf(typeof(Capabilities))) != 0)
                continue;
            devices.Add(new InputDevice { Number = number, Id = DeviceId(number, caps.Name),
                Name = string.Format("{0} · {1}", number + 1, caps.Name) });
        }
        uint preferred = GetPreferredInput();
        var standard = devices.Find(device => device.Number == preferred);
        if (standard != null)
            devices.Insert(0, new InputDevice { Number = standard.Number, Id = "", Name = "Windows-Standardmikrofon" });
        else if (devices.Count > 0)
            devices.Insert(0, new InputDevice { Number = devices[0].Number, Id = "", Name = "Automatisch · " + devices[0].Name });
        return devices;
    }

    static uint GetPreferredInput()
    {
        IntPtr values = Marshal.AllocHGlobal(8);
        try
        {
            uint result = waveInMessage(new IntPtr(-1), PreferredInput, values, IntPtr.Add(values, 4));
            return result == 0 ? unchecked((uint)Marshal.ReadInt32(values)) : uint.MaxValue;
        }
        finally { Marshal.FreeHGlobal(values); }
    }

    static string DeviceId(uint number, string name)
    {
        IntPtr length = Marshal.AllocHGlobal(sizeof(int));
        try
        {
            var device = new IntPtr((long)number);
            if (waveInMessage(device, InterfaceSize, length, IntPtr.Zero) == 0)
            {
                int size = Marshal.ReadInt32(length);
                if (size >= 2 && size <= 16384)
                {
                    IntPtr buffer = Marshal.AllocHGlobal(size);
                    try
                    {
                        if (waveInMessage(device, InterfaceName, buffer, new IntPtr(size)) == 0)
                            return Marshal.PtrToStringUni(buffer, size / 2).TrimEnd('\0');
                    }
                    finally { Marshal.FreeHGlobal(buffer); }
                }
            }
        }
        finally { Marshal.FreeHGlobal(length); }
        return string.Format("wave:{0}:{1}", number, name);
    }
}

sealed class MicrophoneStream : Stream
{
    public const int SampleRate = 16000;
    const int BufferSize = 1600;
    const int MaxQueuedBuffers = 40;
    static readonly uint HeaderSize = (uint)Marshal.SizeOf(typeof(Header));

    [StructLayout(LayoutKind.Sequential)]
    struct Format
    {
        public ushort Tag, Channels;
        public uint Rate, BytesPerSecond;
        public ushort BlockAlignment, BitsPerSample, ExtraSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Header
    {
        public IntPtr Data;
        public uint Length, Recorded;
        public UIntPtr User;
        public uint Flags, Loops;
        public IntPtr Next;
        public UIntPtr Reserved;
    }

    [DllImport("winmm.dll")]
    static extern uint waveInOpen(out IntPtr device, IntPtr number, ref Format format, IntPtr signal, IntPtr user, uint flags);
    [DllImport("winmm.dll")]
    static extern uint waveInStart(IntPtr device);
    [DllImport("winmm.dll")]
    static extern uint waveInReset(IntPtr device);
    [DllImport("winmm.dll")]
    static extern uint waveInClose(IntPtr device);
    [DllImport("winmm.dll")]
    static extern uint waveInPrepareHeader(IntPtr device, IntPtr header, uint size);
    [DllImport("winmm.dll")]
    static extern uint waveInUnprepareHeader(IntPtr device, IntPtr header, uint size);
    [DllImport("winmm.dll")]
    static extern uint waveInAddBuffer(IntPtr device, IntPtr header, uint size);
    [DllImport("winmm.dll", CharSet = CharSet.Unicode)]
    static extern uint waveInGetErrorTextW(uint code, StringBuilder message, uint length);

    readonly AutoResetEvent signal = new AutoResetEvent(false);
    readonly object gate = new object();
    readonly Queue<byte[]> queue = new Queue<byte[]>();
    readonly List<IntPtr> headers = new List<IntPtr>();
    Thread worker;
    IntPtr handle;
    byte[] current;
    int offset;
    long position;
    volatile bool stopped;
    volatile int level = -90;
    volatile string failure;

    public int Level { get { return level; } }
    public string Failure { get { return failure; } }
    public event Action<byte[]> AudioCaptured;

    public MicrophoneStream(InputDevice input)
    {
        var format = new Format { Tag = 1, Channels = 1, Rate = SampleRate, BytesPerSecond = SampleRate * 2,
            BlockAlignment = 2, BitsPerSample = 16 };
        try
        {
            IntPtr device = input.Number == uint.MaxValue ? new IntPtr(-1) : new IntPtr((long)input.Number);
            Check(waveInOpen(out handle, device, ref format, signal.SafeWaitHandle.DangerousGetHandle(), IntPtr.Zero, 0x50000));
            for (int i = 0; i < 5; i++)
            {
                var header = new Header { Data = Marshal.AllocHGlobal(BufferSize), Length = BufferSize };
                IntPtr pointer = Marshal.AllocHGlobal((int)HeaderSize);
                Marshal.StructureToPtr(header, pointer, false);
                headers.Add(pointer);
                Check(waveInPrepareHeader(handle, pointer, HeaderSize));
                Check(waveInAddBuffer(handle, pointer, HeaderSize));
            }
            Check(waveInStart(handle));
            worker = new Thread(Capture) { IsBackground = true, Name = "Rufus microphone" };
            worker.Start();
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    static void Check(uint code)
    {
        if (code == 0) return;
        var error = new StringBuilder(256);
        waveInGetErrorTextW(code, error, (uint)error.Capacity);
        throw new IOException("Mikrofonfehler " + code + ". " + error);
    }

    void Capture()
    {
        try
        {
            int next = 0;
            while (!stopped)
            {
                signal.WaitOne(500);
                while (!stopped)
                {
                    IntPtr pointer = headers[next];
                    var header = (Header)Marshal.PtrToStructure(pointer, typeof(Header));
                    if ((header.Flags & 1) == 0) break;
                    if (header.Recorded != 0)
                    {
                        var audio = new byte[header.Recorded];
                        Marshal.Copy(header.Data, audio, 0, audio.Length);
                        level = LevelOf(audio);
                        lock (gate)
                        {
                            if (queue.Count == MaxQueuedBuffers) queue.Dequeue();
                            queue.Enqueue(audio);
                            Monitor.PulseAll(gate);
                        }
                        var captured = AudioCaptured;
                        if (captured != null) captured(audio);
                    }
                    Check(waveInAddBuffer(handle, pointer, HeaderSize));
                    next = (next + 1) % headers.Count;
                }
            }
        }
        catch (Exception error)
        {
            failure = error.Message;
            lock (gate) Monitor.PulseAll(gate);
        }
    }

    public static int LevelOf(byte[] audio)
    {
        // Use the loudest 20 ms RMS window for both live and recognized audio.
        double peak = 0;
        for (int start = 0; start + 1 < audio.Length; start += 640)
        {
            int end = Math.Min(start + 640, audio.Length & ~1);
            double squares = 0;
            for (int i = start; i < end; i += 2)
            {
                double value = unchecked((short)(audio[i] | audio[i + 1] << 8)) / 32768.0;
                squares += value * value;
            }
            peak = Math.Max(peak, squares / ((end - start) / 2));
        }
        return peak == 0 ? -90 : Math.Max(-90, (int)Math.Round(10 * Math.Log10(peak)));
    }

    public override int Read(byte[] buffer, int index, int count)
    {
        lock (gate)
        {
            int copied = 0;
            while (copied < count && !stopped && failure == null)
            {
                if (current == null)
                {
                    if (queue.Count == 0)
                    {
                        Monitor.Wait(gate);
                        continue;
                    }
                    current = queue.Dequeue();
                    offset = 0;
                }
                int remaining = Math.Min(current.Length - offset, count - copied);
                Buffer.BlockCopy(current, offset, buffer, index + copied, remaining);
                copied += remaining;
                offset += remaining;
                if (offset == current.Length) current = null;
            }
            position += copied;
            return copied;
        }
    }

    protected override void Dispose(bool disposing)
    {
        if (!stopped)
        {
            lock (gate)
            {
                stopped = true;
                Monitor.PulseAll(gate);
            }
            signal.Set();
            if (worker != null) worker.Join();
            if (handle != IntPtr.Zero)
            {
                waveInReset(handle);
                foreach (IntPtr pointer in headers)
                {
                    waveInUnprepareHeader(handle, pointer, HeaderSize);
                    var header = (Header)Marshal.PtrToStructure(pointer, typeof(Header));
                    Marshal.FreeHGlobal(header.Data);
                    Marshal.FreeHGlobal(pointer);
                }
                waveInClose(handle);
            }
            if (disposing) signal.Dispose();
        }
        base.Dispose(disposing);
    }

    public override bool CanRead { get { return true; } }
    public override bool CanWrite { get { return false; } }
    public override bool CanSeek { get { return true; } }
    // System.Speech queries IStream's length even for a live input.
    public override long Length { get { return long.MaxValue; } }
    public override long Position { get { return position; } set { Seek(value, SeekOrigin.Begin); } }
    public override long Seek(long value, SeekOrigin origin)
    {
        long requested = origin == SeekOrigin.Begin ? value :
            origin == SeekOrigin.Current ? position + value : Length + value;
        if (requested != position)
            throw new NotSupportedException("Live microphone seek: " + origin + " " + value + " at " + position);
        return position;
    }
    public override void Flush() { }
    public override void SetLength(long value) { throw new NotSupportedException(); }
    public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
}
