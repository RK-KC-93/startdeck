using System;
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

        private static readonly double[] _hann = new double[FFT_SIZE];
        private static readonly float[] _ring = new float[FFT_SIZE];
        private static int _ringPos = 0;
        private static readonly double[] _smooth = new double[BANDS];

        static void Main() {
            for (int i = 0; i < FFT_SIZE; i++) {
                _hann[i] = 0.5 * (1.0 - Math.Cos(2.0 * Math.PI * i / (FFT_SIZE - 1)));
            }

            Thread stdinWatcher = new Thread(() => {
                try {
                    while (Console.In.ReadLine() != null) {}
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
                    while (_running) {
                        Thread.Sleep(16);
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
            Console.WriteLine(sb.ToString());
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
            Console.WriteLine(sb.ToString());
        }
    }
}
