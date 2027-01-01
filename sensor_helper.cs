using System;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
using LibreHardwareMonitor.Hardware;

namespace StartDeckSensorHelper
{
    internal static class Program
    {
        private static volatile bool _running = true;

        private static string Fmt(float? v, string decimals)
        {
            if (!v.HasValue || float.IsNaN(v.Value) || float.IsInfinity(v.Value))
                return "--";
            return v.Value.ToString("F" + decimals, CultureInfo.InvariantCulture);
        }

        private static string Esc(string s)
        {
            return (s ?? "--").Replace("\\", "\\\\").Replace("\"", "\\\"");
        }

        private static void UpdateAll(Computer comp)
        {
            foreach (IHardware hw in comp.Hardware)
            {
                hw.Update();
                foreach (IHardware sub in hw.SubHardware)
                    sub.Update();
            }
        }

        private static string BuildJson(Computer comp)
        {
            string cpuTemp = "--", cpuLoad = "--", cpuPower = "--";
            string mbCpuTemp = "--";
            string gpuTemp = "--", gpuLoad = "--", gpuPower = "--", gpuFan = "--";
            string igpuTemp = "--", igpuLoad = "--", igpuPower = "--";
            string vramTemp = "--", vramLoad = "--";
            string ramLoad = "--", ramUsed = "--";

            foreach (IHardware hw in comp.Hardware)
            {
                if (hw.HardwareType == HardwareType.Cpu)
                {
                    foreach (ISensor s in hw.Sensors)
                    {
                        string n = (s.Name ?? "").ToLowerInvariant();
                        if (s.SensorType == SensorType.Temperature && s.Value.HasValue && s.Value.Value > 0.0f)
                        {
                            if (n.Contains("tctl") || n.Contains("package") || n.Contains("tdie") || cpuTemp == "--")
                                cpuTemp = Fmt(s.Value, "1");
                        }
                        else if (s.SensorType == SensorType.Load && s.Value.HasValue)
                        {
                            if (n.Contains("total") || cpuLoad == "--")
                                cpuLoad = Fmt(s.Value, "1");
                        }
                        else if (s.SensorType == SensorType.Power && s.Value.HasValue)
                        {
                            if (n.Contains("package") || cpuPower == "--")
                                cpuPower = Fmt(s.Value, "1");
                        }
                    }
                }
                else if (hw.HardwareType == HardwareType.GpuNvidia || hw.HardwareType == HardwareType.GpuAmd || hw.HardwareType == HardwareType.GpuIntel)
                {
                    string hname = (hw.Name ?? "").ToLowerInvariant();
                    bool isIgpu = hname.Contains("radeon(tm) graphics") || (hw.HardwareType == HardwareType.GpuIntel && !hname.Contains("arc"));
                    foreach (ISensor s in hw.Sensors)
                    {
                        string n = (s.Name ?? "").ToLowerInvariant();
                        if (!s.Value.HasValue) continue;
                        if (isIgpu)
                        {
                            if (s.SensorType == SensorType.Temperature && igpuTemp == "--") igpuTemp = Fmt(s.Value, "1");
                            else if (s.SensorType == SensorType.Load && igpuLoad == "--") igpuLoad = Fmt(s.Value, "1");
                            else if (s.SensorType == SensorType.Power && igpuPower == "--") igpuPower = Fmt(s.Value, "1");
                            continue;
                        }
                        if (s.SensorType == SensorType.Temperature)
                        {
                            if (n.Contains("core") && gpuTemp == "--")
                                gpuTemp = Fmt(s.Value, "1");
                            else if ((n.Contains("memory") || n.Contains("vram") || n.Contains("junction")) && vramTemp == "--")
                                vramTemp = Fmt(s.Value, "1");
                        }
                        else if (s.SensorType == SensorType.Load)
                        {
                            if (n == "gpu core" && gpuLoad == "--")
                                gpuLoad = Fmt(s.Value, "1");
                            else if (n == "gpu memory" && vramLoad == "--")
                                vramLoad = Fmt(s.Value, "1");
                        }
                        else if (s.SensorType == SensorType.Power)
                        {
                            if (n.Contains("package") || n.Contains("core") || gpuPower == "--")
                                gpuPower = Fmt(s.Value, "1");
                        }
                        else if (s.SensorType == SensorType.Fan && gpuFan == "--")
                        {
                            gpuFan = Fmt(s.Value, "0");
                        }
                    }
                }
                else if (hw.HardwareType == HardwareType.Memory)
                {
                    string hname = (hw.Name ?? "").ToLowerInvariant();
                    if (hname == "virtual memory") continue;
                    foreach (ISensor s in hw.Sensors)
                    {
                        string n = (s.Name ?? "").ToLowerInvariant();
                        if (!s.Value.HasValue) continue;
                        if (s.SensorType == SensorType.Load && ramLoad == "--")
                            ramLoad = Fmt(s.Value, "1");
                        else if (s.SensorType == SensorType.Data && n.Contains("used") && ramUsed == "--")
                            ramUsed = Fmt(s.Value, "1");
                    }
                }
                else if (hw.HardwareType == HardwareType.Motherboard)
                {
                    foreach (ISensor s in hw.Sensors)
                    {
                        if (s.SensorType == SensorType.Temperature && s.Value.HasValue && s.Value.Value > 0.0f && s.Value.Value < 125.0f)
                        {
                            string n = (s.Name ?? "").ToLowerInvariant();
                            if (n.Contains("cpu") || (mbCpuTemp == "--" && n.Contains("package")))
                                mbCpuTemp = Fmt(s.Value, "1");
                        }
                    }
                    foreach (IHardware sub in hw.SubHardware)
                    {
                        foreach (ISensor s in sub.Sensors)
                        {
                            if (s.SensorType == SensorType.Temperature && s.Value.HasValue && s.Value.Value > 0.0f && s.Value.Value < 125.0f)
                            {
                                string n = (s.Name ?? "").ToLowerInvariant();
                                if (n.Contains("cpu") || (mbCpuTemp == "--" && n.Contains("package")))
                                    mbCpuTemp = Fmt(s.Value, "1");
                            }
                        }
                    }
                }
            }

            if (cpuTemp == "--" && mbCpuTemp != "--") cpuTemp = mbCpuTemp;
            if (gpuTemp == "--") gpuTemp = igpuTemp;
            if (gpuLoad == "--") gpuLoad = igpuLoad;
            if (gpuPower == "--") gpuPower = igpuPower;

            var sb = new StringBuilder(256);
            sb.Append("{\"cpu\":{\"temp\":\"").Append(Esc(cpuTemp))
              .Append("\",\"load\":\"").Append(Esc(cpuLoad))
              .Append("\",\"power\":\"").Append(Esc(cpuPower))
              .Append("\"},\"gpu\":{\"temp\":\"").Append(Esc(gpuTemp))
              .Append("\",\"load\":\"").Append(Esc(gpuLoad))
              .Append("\",\"power\":\"").Append(Esc(gpuPower))
              .Append("\",\"fan\":\"").Append(Esc(gpuFan))
              .Append("\"},\"vram\":{\"temp\":\"").Append(Esc(vramTemp))
              .Append("\",\"load\":\"").Append(Esc(vramLoad))
              .Append("\"},\"ram\":{\"load\":\"").Append(Esc(ramLoad))
              .Append("\",\"used_gb\":\"").Append(Esc(ramUsed)).Append("\"}}");
            return sb.ToString();
        }

        private static void Main()
        {
            var stdinThread = new Thread(() =>
            {
                try
                {
                    var buf = new char[16];
                    while (Console.In.Read(buf, 0, buf.Length) > 0) { }
                }
                catch { }
                _running = false;
            });
            stdinThread.IsBackground = true;
            stdinThread.Start();

            var comp = new Computer
            {
                IsCpuEnabled = true,
                IsGpuEnabled = true,
                IsMemoryEnabled = true,
                IsMotherboardEnabled = true,
                IsControllerEnabled = false,
                IsNetworkEnabled = false,
                IsStorageEnabled = false
            };

            try
            {
                comp.Open();
                UpdateAll(comp);
                while (_running)
                {
                    UpdateAll(comp);
                    Console.WriteLine(BuildJson(comp));
                    Console.Out.Flush();
                    for (int i = 0; i < 15 && _running; i++)
                        Thread.Sleep(100);
                }
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("ERR: " + ex.Message);
            }
            finally
            {
                try { comp.Close(); } catch { }
            }
        }
    }
}
