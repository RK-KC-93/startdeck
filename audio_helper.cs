using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace StartDeckAudio {
    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    internal class MMDeviceEnumerator {}

    [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDeviceEnumerator {
        int EnumAudioEndpoints(int dataFlow, int dwStateMask, out IntPtr ppDevices);
        int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppEndpoint);
    }

    [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDevice {
        int Activate(ref Guid iid, uint dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
    }

    [ComImport, Guid("1CB9AD4C-DBFA-4c32-B178-C2F568A703B2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioClient {
        int Initialize(int ShareMode, int StreamFlags, long hnsBufferDuration, long hnsPeriodicity, IntPtr pFormat, IntPtr AudioSessionGuid);
        int GetBufferSize(out uint pNumBufferFrames);
        int GetStreamLatency(out long phnsLatency);
        int GetCurrentPadding(out uint pNumPaddingFrames);
        int IsFormatSupported(int ShareMode, IntPtr pFormat, out IntPtr ppClosestMatch);
        int GetMixFormat(out IntPtr ppDeviceFormat);
        int GetDevicePeriod(out long phnsDefaultDevicePeriod, out long phnsMinimumDevicePeriod);
        int Start();
        int Stop();
        int Reset();
        int SetEventHandle(IntPtr eventHandle);
        int GetService(ref Guid riid, [MarshalAs(UnmanagedType.IUnknown)] out object ppv);
    }

    [ComImport, Guid("C8ADBD64-E71E-48a0-A4DE-185C395CD317"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioCaptureClient {
        int GetBuffer(out IntPtr ppData, out uint pNumFramesToRead, out uint pdwFlags, out ulong pu64DevicePosition, out ulong pu64QPCPosition);
        int ReleaseBuffer(uint NumFramesRead);
        int GetNextPacketSize(out uint pNumFramesInNextPacket);
    }

    [ComImport, Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioEndpointVolume {
        [PreserveSig] int RegisterControlChangeNotify(IntPtr pNotify);
        [PreserveSig] int UnregisterControlChangeNotify(IntPtr pNotify);
        [PreserveSig] int GetChannelCount(out uint pnChannelCount);
        [PreserveSig] int SetMasterVolumeLevel(float fLevelDB, ref Guid pguidEventContext);
        [PreserveSig] int SetMasterVolumeLevelScalar(float fLevel, ref Guid pguidEventContext);
        [PreserveSig] int GetMasterVolumeLevel(out float pfLevelDB);
        [PreserveSig] int GetMasterVolumeLevelScalar(out float pfLevel);
        [PreserveSig] int SetChannelVolumeLevel(uint nChannel, float fLevelDB, ref Guid pguidEventContext);
        [PreserveSig] int SetChannelVolumeLevelScalar(uint nChannel, float fLevel, ref Guid pguidEventContext);
        [PreserveSig] int GetChannelVolumeLevel(uint nChannel, out float pfLevelDB);
        [PreserveSig] int GetChannelVolumeLevelScalar(uint nChannel, out float pfLevel);
        [PreserveSig] int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, ref Guid pguidEventContext);
        [PreserveSig] int GetMute([MarshalAs(UnmanagedType.Bool)] out bool pbMute);
    }

    [ComImport, Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioSessionManager2 {
        [PreserveSig] int GetAudioSessionControl(IntPtr AudioSessionGuid, uint StreamFlags, out IntPtr SessionControl);
        [PreserveSig] int GetSimpleAudioVolume(IntPtr AudioSessionGuid, uint StreamFlags, out IntPtr AudioVolume);
        [PreserveSig] int GetSessionEnumerator(out IAudioSessionEnumerator SessionEnum);
    }

    [ComImport, Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioSessionEnumerator {
        [PreserveSig] int GetCount(out int SessionCount);
        [PreserveSig] int GetSession(int SessionIndex, out IAudioSessionControl Session);
    }

    [ComImport, Guid("F4B1A599-7266-4319-A8CA-E70ACB11E8CD"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioSessionControl {
        [PreserveSig] int GetState(out int pRetVal);
    }

    [ComImport, Guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioSessionControl2 {
        [PreserveSig] int GetState(out int pRetVal);
        [PreserveSig] int GetDisplayName([MarshalAs(UnmanagedType.LPWStr)] out string pRetVal);
        [PreserveSig] int SetDisplayName([MarshalAs(UnmanagedType.LPWStr)] string Value, ref Guid EventContext);
        [PreserveSig] int GetIconPath([MarshalAs(UnmanagedType.LPWStr)] out string pRetVal);
        [PreserveSig] int SetIconPath([MarshalAs(UnmanagedType.LPWStr)] string Value, ref Guid EventContext);
        [PreserveSig] int GetGroupingParam(out Guid pRetVal);
        [PreserveSig] int SetGroupingParam(ref Guid Override, ref Guid EventContext);
        [PreserveSig] int RegisterAudioSessionNotification(IntPtr NewNotifications);
        [PreserveSig] int UnregisterAudioSessionNotification(IntPtr NewNotifications);
        [PreserveSig] int GetSessionIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string pRetVal);
        [PreserveSig] int GetSessionInstanceIdentifier([MarshalAs(UnmanagedType.LPWStr)] out string pRetVal);
        [PreserveSig] int GetProcessId(out uint pRetVal);
        [PreserveSig] int IsSystemSoundsSession();
        [PreserveSig] int SetDuckingPreference([MarshalAs(UnmanagedType.Bool)] bool optOut);
    }

    [ComImport, Guid("87CE5498-68D6-44E5-9215-6DA47EF883D8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface ISimpleAudioVolume {
        [PreserveSig] int SetMasterVolume(float fLevel, ref Guid EventContext);
        [PreserveSig] int GetMasterVolume(out float pfLevel);
        [PreserveSig] int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, ref Guid EventContext);
        [PreserveSig] int GetMute([MarshalAs(UnmanagedType.Bool)] out bool pbMute);
    }

    [StructLayout(LayoutKind.Sequential)]
    internal struct WAVEFORMATEX {
        public ushort wFormatTag;
        public ushort nChannels;
        public uint nSamplesPerSec;
        public uint nAvgBytesPerSec;
        public ushort nBlockAlign;
        public ushort wBitsPerSample;
        public ushort cbSize;
    }

    internal static class Program {
        private const int FFT_SIZE = 512;
        private const int BANDS = 32;
        private const int AUDCLNT_SHAREMODE_SHARED = 0;
        private const int AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000;
        private const uint CLSCTX_ALL = 23;
        private static volatile bool _running = true;
        private static readonly object _outLock = new object();
        private static readonly object _volLock = new object();
        private static IAudioEndpointVolume _epVol = null;
        private static IAudioSessionManager2 _sessMgr = null;
        private static int _lastVol = -1;
        private static int _lastMuted = -1;
        private static string _lastAppVolJson = "";

        private static readonly double[] _hann = new double[FFT_SIZE];
        private static readonly float[] _ring = new float[FFT_SIZE];
        private static int _ringPos = 0;
        private static readonly double[] _smooth = new double[BANDS];

        private static void EmitVolume(bool force) {
            try {
                float scalar = 0f;
                bool muted = false;
                lock (_volLock) {
                    if (_epVol == null) return;
                    if (_epVol.GetMasterVolumeLevelScalar(out scalar) != 0) return;
                    if (_epVol.GetMute(out muted) != 0) return;
                }
                int lvl = Math.Max(0, Math.Min(100, (int)Math.Round(scalar * 100.0f)));
                int m = muted ? 1 : 0;
                if (force || lvl != _lastVol || m != _lastMuted) {
                    _lastVol = lvl;
                    _lastMuted = m;
                    lock (_outLock) {
                        Console.WriteLine("V " + lvl + " " + m);
                    }
                }
            } catch {}
        }

        private class AppVolAgg {
            public int Level;
            public int Muted;
            public int Active;
        }

        private static string ResolveProcName(uint pid) {
            try {
                using (var p = Process.GetProcessById((int)pid)) {
                    return (p.ProcessName ?? "").ToLowerInvariant();
                }
            } catch {
                return "";
            }
        }

        private static void EmitAppVolumes(bool force) {
            try {
                IAudioSessionEnumerator enumObj = null;
                lock (_volLock) {
                    if (_sessMgr == null) return;
                    if (_sessMgr.GetSessionEnumerator(out enumObj) != 0 || enumObj == null) return;
                }
                int count = 0;
                if (enumObj.GetCount(out count) != 0 || count <= 0) return;
                var map = new Dictionary<string, AppVolAgg>();
                for (int i = 0; i < count; i++) {
                    IAudioSessionControl ctrl = null;
                    if (enumObj.GetSession(i, out ctrl) != 0 || ctrl == null) continue;
                    int state = 0;
                    if (ctrl.GetState(out state) != 0 || state == 2) continue; // skip expired
                    var ctrl2 = ctrl as IAudioSessionControl2;
                    if (ctrl2 == null) continue;
                    if (ctrl2.IsSystemSoundsSession() == 0) continue;
                    uint pid = 0;
                    if (ctrl2.GetProcessId(out pid) != 0 || pid == 0) continue;
                    string proc = ResolveProcName(pid);
                    if (string.IsNullOrEmpty(proc)) continue;
                    var sav = ctrl as ISimpleAudioVolume;
                    if (sav == null) continue;
                    float fvol = 1.0f;
                    bool bmute = false;
                    if (sav.GetMasterVolume(out fvol) != 0) continue;
                    if (sav.GetMute(out bmute) != 0) continue;
                    int lvl = Math.Max(0, Math.Min(100, (int)Math.Round(fvol * 100.0f)));
                    int m = bmute ? 1 : 0;
                    int act = (state == 1) ? 1 : 0;
                    AppVolAgg cur;
                    if (!map.TryGetValue(proc, out cur)) {
                        map[proc] = new AppVolAgg { Level = lvl, Muted = m, Active = act };
                    } else {
                        if (act == 1 && cur.Active == 0) {
                            cur.Active = 1;
                            cur.Level = lvl;
                            cur.Muted = m;
                        }
                    }
                }
                var sb = new StringBuilder(256);
                sb.Append("A [");
                bool first = true;
                foreach (var kv in map) {
                    if (!first) sb.Append(',');
                    first = false;
                    sb.Append("{\"p\":\"");
                    sb.Append(kv.Key.Replace("\\", "\\\\").Replace("\"", "\\\""));
                    sb.Append("\",\"v\":");
                    sb.Append(kv.Value.Level);
                    sb.Append(",\"m\":");
                    sb.Append(kv.Value.Muted);
                    sb.Append(",\"a\":");
                    sb.Append(kv.Value.Active);
                    sb.Append('}');
                }
                sb.Append(']');
                string line = sb.ToString();
                if (force || line != _lastAppVolJson) {
                    _lastAppVolJson = line;
                    lock (_outLock) {
                        Console.WriteLine(line);
                    }
                }
            } catch {}
        }

        private static void SetAppVolume(string targetProc, int? level, int? muteMode) {
            try {
                if (string.IsNullOrEmpty(targetProc)) return;
                IAudioSessionEnumerator enumObj = null;
                lock (_volLock) {
                    if (_sessMgr == null) return;
                    if (_sessMgr.GetSessionEnumerator(out enumObj) != 0 || enumObj == null) return;
                }
                int count = 0;
                if (enumObj.GetCount(out count) != 0 || count <= 0) return;
                Guid ctx = Guid.Empty;
                for (int i = 0; i < count; i++) {
                    IAudioSessionControl ctrl = null;
                    if (enumObj.GetSession(i, out ctrl) != 0 || ctrl == null) continue;
                    var ctrl2 = ctrl as IAudioSessionControl2;
                    if (ctrl2 == null) continue;
                    uint pid = 0;
                    if (ctrl2.GetProcessId(out pid) != 0 || pid == 0) continue;
                    string proc = ResolveProcName(pid);
                    if (!string.Equals(proc, targetProc, StringComparison.OrdinalIgnoreCase)) continue;
                    var sav = ctrl as ISimpleAudioVolume;
                    if (sav == null) continue;
                    if (level.HasValue) {
                        int v = Math.Max(0, Math.Min(100, level.Value));
                        sav.SetMasterVolume(v / 100.0f, ref ctx);
                        if (v > 0) sav.SetMute(false, ref ctx);
                    }
                    if (muteMode.HasValue) {
                        if (muteMode.Value == -1) {
                            bool curM = false;
                            if (sav.GetMute(out curM) == 0) sav.SetMute(!curM, ref ctx);
                        } else {
                            sav.SetMute(muteMode.Value == 1, ref ctx);
                        }
                    }
                }
            } catch {}
            EmitAppVolumes(true);
        }

        static void Main() {
            for (int i = 0; i < FFT_SIZE; i++) {
                _hann[i] = 0.5 * (1.0 - Math.Cos(2.0 * Math.PI * i / (FFT_SIZE - 1)));
            }

            Thread stdinWatcher = new Thread(() => {
                try {
                    string line;
                    while ((line = Console.In.ReadLine()) != null) {
                        string cmd = line.Trim();
                        if (cmd.Length == 0) continue;
                        if (cmd.StartsWith("VOL ", StringComparison.Ordinal)) {
                            int v;
                            if (int.TryParse(cmd.Substring(4).Trim(), out v)) {
                                v = Math.Max(0, Math.Min(100, v));
                                Guid ctx = Guid.Empty;
                                lock (_volLock) {
                                    if (_epVol != null) {
                                        _epVol.SetMasterVolumeLevelScalar(v / 100.0f, ref ctx);
                                        if (v > 0) _epVol.SetMute(false, ref ctx);
                                    }
                                }
                                EmitVolume(true);
                            }
                        } else if (cmd == "MUTE") {
                            Guid ctx = Guid.Empty;
                            lock (_volLock) {
                                if (_epVol != null) {
                                    bool m = false;
                                    if (_epVol.GetMute(out m) == 0) {
                                        _epVol.SetMute(!m, ref ctx);
                                    }
                                }
                            }
                            EmitVolume(true);
                        } else if (cmd == "MUTE 0" || cmd == "MUTE 1") {
                            Guid ctx = Guid.Empty;
                            bool m = (cmd == "MUTE 1");
                            lock (_volLock) {
                                if (_epVol != null) {
                                    _epVol.SetMute(m, ref ctx);
                                }
                            }
                            EmitVolume(true);
                        } else if (cmd == "GETVOL") {
                            EmitVolume(true);
                            EmitAppVolumes(true);
                        } else if (cmd.StartsWith("APPVOL ", StringComparison.Ordinal)) {
                            string rest = cmd.Substring(7).Trim();
                            int sp = rest.LastIndexOf(' ');
                            if (sp > 0) {
                                string proc = rest.Substring(0, sp).Trim();
                                int v;
                                if (int.TryParse(rest.Substring(sp + 1).Trim(), out v)) {
                                    SetAppVolume(proc, v, null);
                                }
                            }
                        } else if (cmd.StartsWith("APPMUTE ", StringComparison.Ordinal)) {
                            string rest = cmd.Substring(8).Trim();
                            int sp = rest.LastIndexOf(' ');
                            if (sp > 0) {
                                string last = rest.Substring(sp + 1).Trim();
                                if (last == "0" || last == "1") {
                                    SetAppVolume(rest.Substring(0, sp).Trim(), null, last == "1" ? 1 : 0);
                                } else {
                                    SetAppVolume(rest, null, -1);
                                }
                            } else if (rest.Length > 0) {
                                SetAppVolume(rest, null, -1);
                            }
                        }
                    }
                } catch {}
                _running = false;
            });
            stdinWatcher.IsBackground = true;
            stdinWatcher.Start();

            while (_running) {
                try {
                    RunLoopback();
                } catch {
                    EmitDecay();
                    Thread.Sleep(500);
                }
            }
        }

        private static void RunLoopback() {
            var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumerator());
            IMMDevice device;
            int hr = enumerator.GetDefaultAudioEndpoint(0, 0, out device);
            if (hr != 0 || device == null) {
                EmitDecay();
                Thread.Sleep(500);
                return;
            }

            try {
                Guid iidEpVol = typeof(IAudioEndpointVolume).GUID;
                object objEpVol;
                if (device.Activate(ref iidEpVol, CLSCTX_ALL, IntPtr.Zero, out objEpVol) == 0 && objEpVol != null) {
                    lock (_volLock) {
                        _epVol = (IAudioEndpointVolume)objEpVol;
                    }
                    EmitVolume(true);
                }
            } catch {}

            try {
                Guid iidSessMgr = typeof(IAudioSessionManager2).GUID;
                object objSessMgr;
                if (device.Activate(ref iidSessMgr, CLSCTX_ALL, IntPtr.Zero, out objSessMgr) == 0 && objSessMgr != null) {
                    lock (_volLock) {
                        _sessMgr = (IAudioSessionManager2)objSessMgr;
                    }
                    EmitAppVolumes(true);
                }
            } catch {}

            Guid iidAudioClient = typeof(IAudioClient).GUID;
            object objClient;
            hr = device.Activate(ref iidAudioClient, CLSCTX_ALL, IntPtr.Zero, out objClient);
            if (hr != 0 || objClient == null) {
                EmitDecay();
                Thread.Sleep(500);
                return;
            }
            var audioClient = (IAudioClient)objClient;

            IntPtr pFmt = IntPtr.Zero;
            hr = audioClient.GetMixFormat(out pFmt);
            if (hr != 0 || pFmt == IntPtr.Zero) {
                EmitDecay();
                Thread.Sleep(500);
                return;
            }

            try {
                WAVEFORMATEX wfx = (WAVEFORMATEX)Marshal.PtrToStructure(pFmt, typeof(WAVEFORMATEX));
                int channels = Math.Max(1, (int)wfx.nChannels);
                int sampleRate = Math.Max(8000, (int)wfx.nSamplesPerSec);
                int bits = (int)wfx.wBitsPerSample;
                int blockAlign = Math.Max(1, (int)wfx.nBlockAlign);
                bool isFloat = (wfx.wFormatTag == 3);
                if (wfx.wFormatTag == 0xFFFE && wfx.cbSize >= 22) {
                    // WAVE_FORMAT_EXTENSIBLE SubFormat GUID first 4 bytes at offset 24: 0x00000003 = IEEE_FLOAT
                    int subFmt = Marshal.ReadInt32(pFmt, 24);
                    isFloat = (subFmt == 3);
                }

                hr = audioClient.Initialize(AUDCLNT_SHAREMODE_SHARED, AUDCLNT_STREAMFLAGS_LOOPBACK, 1000000, 0, pFmt, IntPtr.Zero);
                if (hr != 0) {
                    EmitDecay();
                    Thread.Sleep(500);
                    return;
                }

                Guid iidCapture = typeof(IAudioCaptureClient).GUID;
                object objCap;
                hr = audioClient.GetService(ref iidCapture, out objCap);
                if (hr != 0 || objCap == null) {
                    EmitDecay();
                    Thread.Sleep(500);
                    return;
                }
                var cap = (IAudioCaptureClient)objCap;

                audioClient.Start();
                try {
                    byte[] rawBuf = new byte[65536];
                    int volTick = 0;
                    while (_running) {
                        Thread.Sleep(16);
                        volTick++;
                        if (volTick % 10 == 0) {
                            EmitVolume(volTick % 60 == 0);
                        }
                        if (volTick % 25 == 0) {
                            EmitAppVolumes(volTick % 125 == 0);
                        }
                        uint pkt = 0;
                        int gotAudio = 0;
                        while (cap.GetNextPacketSize(out pkt) == 0 && pkt > 0) {
                            IntPtr pData;
                            uint frames;
                            uint flags;
                            ulong pos, qpc;
                            int ghr = cap.GetBuffer(out pData, out frames, out flags, out pos, out qpc);
                            if (ghr != 0) {
                                if (ghr == unchecked((int)0x88890004)) return; // AUDCLNT_E_DEVICE_INVALIDATED
                                break;
                            }
                            try {
                                int byteCount = (int)frames * blockAlign;
                                if ((flags & 2) != 0 || pData == IntPtr.Zero) {
                                    for (uint f = 0; f < frames; f++) PushSample(0f);
                                } else {
                                    if (rawBuf.Length < byteCount) rawBuf = new byte[byteCount];
                                    Marshal.Copy(pData, rawBuf, 0, byteCount);
                                    for (int f = 0; f < (int)frames; f++) {
                                        float sum = 0f;
                                        int fOff = f * blockAlign;
                                        for (int c = 0; c < channels; c++) {
                                            if (isFloat && bits == 32) {
                                                sum += BitConverter.ToSingle(rawBuf, fOff + c * 4);
                                            } else if (bits == 16) {
                                                sum += BitConverter.ToInt16(rawBuf, fOff + c * 2) / 32768f;
                                            }
                                        }
                                        float mono = sum / channels;
                                        PushSample(mono);
                                        if (Math.Abs(mono) > 0.0005f) gotAudio = 1;
                                    }
                                }
                            } finally {
                                cap.ReleaseBuffer(frames);
                            }
                        }
                        if (gotAudio == 0) {
                            EmitDecay();
                        } else {
                            ComputeAndEmit(sampleRate);
                        }
                    }
                } finally {
                    try { audioClient.Stop(); } catch {}
                }
            } finally {
                Marshal.FreeCoTaskMem(pFmt);
            }
        }

        private static void PushSample(float s) {
            _ring[_ringPos] = s;
            _ringPos = (_ringPos + 1) & (FFT_SIZE - 1);
        }

        private static void EmitDecay() {
            var sb = new StringBuilder(128);
            sb.Append('[');
            for (int b = 0; b < BANDS; b++) {
                _smooth[b] *= 0.72;
                if (_smooth[b] < 0.5) _smooth[b] = 0.0;
                if (b > 0) sb.Append(',');
                sb.Append((int)Math.Round(_smooth[b]));
            }
            sb.Append(']');
            lock (_outLock) {
                Console.WriteLine(sb.ToString());
            }
        }

        private static void ComputeAndEmit(int sampleRate) {
            double[] re = new double[FFT_SIZE];
            double[] im = new double[FFT_SIZE];
            for (int i = 0; i < FFT_SIZE; i++) {
                int idx = (_ringPos + i) & (FFT_SIZE - 1);
                re[i] = _ring[idx] * _hann[i];
            }

            // In-place Cooley-Tukey Radix-2 FFT
            int j = 0;
            for (int i = 0; i < FFT_SIZE; i++) {
                if (i < j) {
                    double tr = re[i]; re[i] = re[j]; re[j] = tr;
                    double ti = im[i]; im[i] = im[j]; im[j] = ti;
                }
                int bit = FFT_SIZE >> 1;
                while (bit > 0 && (j & bit) != 0) {
                    j ^= bit;
                    bit >>= 1;
                }
                j |= bit;
            }
            for (int len = 2; len <= FFT_SIZE; len <<= 1) {
                double ang = -2.0 * Math.PI / len;
                double wlenR = Math.Cos(ang);
                double wlenI = Math.Sin(ang);
                for (int i = 0; i < FFT_SIZE; i += len) {
                    double wR = 1.0, wI = 0.0;
                    for (int k = 0; k < len / 2; k++) {
                        double uR = re[i + k], uI = im[i + k];
                        double vR = re[i + k + len / 2] * wR - im[i + k + len / 2] * wI;
                        double vI = re[i + k + len / 2] * wI + im[i + k + len / 2] * wR;
                        re[i + k] = uR + vR;
                        im[i + k] = uI + vI;
                        re[i + k + len / 2] = uR - vR;
                        im[i + k + len / 2] = uI - vI;
                        double nwR = wR * wlenR - wI * wlenI;
                        wI = wR * wlenI + wI * wlenR;
                        wR = nwR;
                    }
                }
            }

            double minHz = 45.0;
            double maxHz = Math.Min(14000.0, sampleRate * 0.45);
            double binHz = (double)sampleRate / FFT_SIZE;
            var sb = new StringBuilder(160);
            sb.Append('[');
            for (int b = 0; b < BANDS; b++) {
                double f0 = minHz * Math.Pow(maxHz / minHz, (double)b / BANDS);
                double f1 = minHz * Math.Pow(maxHz / minHz, (double)(b + 1) / BANDS);
                int b0 = Math.Max(1, (int)Math.Floor(f0 / binHz));
                int b1 = Math.Min(FFT_SIZE / 2 - 1, Math.Max(b0, (int)Math.Ceiling(f1 / binHz)));
                double peak = 0.0;
                for (int k = b0; k <= b1; k++) {
                    double mag = Math.Sqrt(re[k] * re[k] + im[k] * im[k]) / (FFT_SIZE * 0.25);
                    if (mag > peak) peak = mag;
                }
                // Bass & treble emphasis + perceptual scaling
                double weight = (b < 8) ? 1.35 : ((b >= 22) ? 1.60 : 1.15);
                double scaled = Math.Pow(Math.Min(1.0, peak * weight * 3.2), 0.65) * 100.0;
                if (scaled > _smooth[b]) {
                    _smooth[b] = _smooth[b] * 0.08 + scaled * 0.92;
                } else {
                    _smooth[b] = _smooth[b] * 0.55 + scaled * 0.45;
                }
                int iv = Math.Max(0, Math.Min(100, (int)Math.Round(_smooth[b])));
                if (b > 0) sb.Append(',');
                sb.Append(iv);
            }
            sb.Append(']');
            lock (_outLock) {
                Console.WriteLine(sb.ToString());
            }
        }
    }
}
