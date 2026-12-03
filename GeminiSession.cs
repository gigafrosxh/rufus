using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using Microsoft.Win32;

sealed class GeminiSession : IDisposable
{
    const string KeyPath = @"Software\RufusVoiceAssistant";
    const string ValueName = "GeminiLiveKey";
    readonly BlockingCollection<string> outgoing = new BlockingCollection<string>(24);
    readonly Process process;
    readonly Thread writer;
    int disposed;

    public static bool HasKey
    {
        get
        {
            using (var key = Registry.CurrentUser.OpenSubKey(KeyPath))
                return key != null && key.GetValue(ValueName) is byte[];
        }
    }

    public static void SaveKey(string value)
    {
        using (var key = Registry.CurrentUser.CreateSubKey(KeyPath))
        {
            if (string.IsNullOrWhiteSpace(value)) key.DeleteValue(ValueName, false);
            else key.SetValue(ValueName, ProtectedData.Protect(
                Encoding.UTF8.GetBytes(value.Trim()), null, DataProtectionScope.CurrentUser), RegistryValueKind.Binary);
        }
    }

    static string ReadKey()
    {
        using (var key = Registry.CurrentUser.OpenSubKey(KeyPath))
        {
            var bytes = key == null ? null : key.GetValue(ValueName) as byte[];
            if (bytes == null) throw new InvalidOperationException("Bitte zuerst einen Gemini-API-Schlüssel hinterlegen.");
            return Encoding.UTF8.GetString(ProtectedData.Unprotect(bytes, null, DataProtectionScope.CurrentUser));
        }
    }

    public GeminiSession(string workspace, Action<GeminiSession, string, string, string> publish)
    {
        var start = new ProcessStartInfo
        {
            FileName = "python.exe", Arguments = "-u gemini_live.py", WorkingDirectory = workspace,
            CreateNoWindow = true, UseShellExecute = false, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8
        };
        start.EnvironmentVariables["GEMINI_API_KEY"] = ReadKey();
        using (var desktop = Process.GetCurrentProcess())
            start.EnvironmentVariables["RUFUS_DESKTOP_PID"] = desktop.Id.ToString();
        process = new Process { StartInfo = start, EnableRaisingEvents = true };
        process.OutputDataReceived += delegate(object sender, DataReceivedEventArgs e)
        {
            if (e.Data == null)
            {
                publish(this, "exit", null, null);
                return;
            }
            if (e.Data.Length == 0) return;
            try
            {
                var message = new JavaScriptSerializer().Deserialize<Dictionary<string, string>>(e.Data);
                string kind, id, text;
                message.TryGetValue("kind", out kind);
                message.TryGetValue("id", out id);
                message.TryGetValue("text", out text);
                publish(this, kind, id, text);
            }
            catch (ArgumentException) { }
            catch (InvalidOperationException) { }
        };
        // The helper reports sanitized errors over stdout.
        process.ErrorDataReceived += delegate { };
        try
        {
            process.Start();
            start.EnvironmentVariables.Remove("GEMINI_API_KEY");
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            writer = new Thread(WriteMessages) { IsBackground = true, Name = "Rufus Gemini audio" };
            writer.Start();
        }
        catch
        {
            process.Dispose();
            throw;
        }
    }

    void WriteMessages()
    {
        try
        {
            foreach (string message in outgoing.GetConsumingEnumerable())
            {
                byte[] bytes = Encoding.UTF8.GetBytes(message + "\n");
                process.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                process.StandardInput.BaseStream.Flush();
            }
        }
        catch (IOException) { }
        catch (InvalidOperationException) { }
    }

    public void AddAudio(byte[] audio)
    {
        if (Volatile.Read(ref disposed) != 0) return;
        Enqueue("{\"kind\":\"audio\",\"data\":\"" + Convert.ToBase64String(audio) + "\"}", false);
    }

    public void Result(string id, string answer, string tool = "codex_auftrag")
    {
        string json = new JavaScriptSerializer().Serialize(new { kind = "result", id = id, answer = answer, tool = tool });
        Enqueue(json, true);
    }

    void Enqueue(string value, bool priority)
    {
        try
        {
            if (!outgoing.TryAdd(value) && priority)
            {
                string ignored;
                outgoing.TryTake(out ignored);
                outgoing.TryAdd(value);
            }
        }
        catch (InvalidOperationException) { }
    }

    public void Dispose()
    {
        if (Interlocked.Exchange(ref disposed, 1) != 0) return;
        outgoing.CompleteAdding();
        try { if (!process.HasExited) process.Kill(); }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { }
        writer.Join(500);
        process.Dispose();
    }
}
