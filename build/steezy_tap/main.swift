// steezy-tap: captures what this Mac is playing (all apps, the same sound as the
// headphone / aux jack) with a Core Audio process tap (macOS 14.2+), and writes it
// to stdout as raw float32 little-endian interleaved stereo.
//
// stdout: one header line "STEEZYTAP rate=<hz> ch=2 fmt=f32le\n", then raw samples.
// --probe N : capture N seconds, print "peak=<0..1> rate=<hz>" to stdout, write no audio.
// Exit codes: 0 ok, 2 macOS too old, 3 tap refused, 4 aggregate device failed, 5 start failed.
// macOS asks for "System Audio Recording" on first use (NSAudioCaptureUsageDescription
// in the app's Info.plist). If refused, the tap delivers silence.
import Foundation
import CoreAudio
import AudioToolbox

setvbuf(stdout, nil, _IOFBF, 1 << 16)
func fail(_ code: Int32, _ msg: String) -> Never {
    FileHandle.standardError.write(("steezy-tap: " + msg + "\n").data(using: .utf8)!)
    exit(code)
}

var probeSeconds: Double? = nil
let args = CommandLine.arguments
if let i = args.firstIndex(of: "--probe") { probeSeconds = (i + 1 < args.count) ? Double(args[i + 1]) ?? 2 : 2 }

guard #available(macOS 14.2, *) else { fail(2, "needs macOS 14.2 or newer") }

func getProp<T>(_ obj: AudioObjectID, _ sel: AudioObjectPropertySelector, _ value: inout T) -> OSStatus {
    var addr = AudioObjectPropertyAddress(mSelector: sel, mScope: kAudioObjectPropertyScopeGlobal,
                                          mElement: kAudioObjectPropertyElementMain)
    var size = UInt32(MemoryLayout<T>.size)
    return AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, &value)
}

// 1. The tap: everything every app plays, mixed to stereo.
let desc = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
desc.uuid = UUID()
desc.isPrivate = true
desc.muteBehavior = .unmuted
var tapID = AudioObjectID(kAudioObjectUnknown)
var st = AudioHardwareCreateProcessTap(desc, &tapID)
if st != noErr || tapID == kAudioObjectUnknown { fail(3, "process tap refused (\(st))") }

var fmt = AudioStreamBasicDescription()
st = getProp(tapID, kAudioTapPropertyFormat, &fmt)
if st != noErr { fail(3, "tap format unreadable (\(st))") }

// 2. A private aggregate device that holds only the tap (invisible in Sound settings).
var outDev = AudioObjectID(kAudioObjectUnknown)
_ = getProp(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultSystemOutputDevice, &outDev)
var outUIDRef: Unmanaged<CFString>? = nil
_ = getProp(outDev, kAudioDevicePropertyDeviceUID, &outUIDRef)
let outUID: CFString = outUIDRef?.takeRetainedValue() ?? ("" as CFString)
let aggUID = "steezy-tap-" + UUID().uuidString
let aggDesc: [String: Any] = [
    kAudioAggregateDeviceNameKey: "Steezy Computer Output",
    kAudioAggregateDeviceUIDKey: aggUID,
    kAudioAggregateDeviceMainSubDeviceKey: outUID as String,
    kAudioAggregateDeviceIsPrivateKey: true,
    kAudioAggregateDeviceIsStackedKey: false,
    kAudioAggregateDeviceTapAutoStartKey: true,
    kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: outUID as String]],
    kAudioAggregateDeviceTapListKey: [[kAudioSubTapDriftCompensationKey: true,
                                       kAudioSubTapUIDKey: desc.uuid.uuidString]],
]
var aggID = AudioObjectID(kAudioObjectUnknown)
st = AudioHardwareCreateAggregateDevice(aggDesc as CFDictionary, &aggID)
if st != noErr { AudioHardwareDestroyProcessTap(tapID); fail(4, "aggregate device failed (\(st))") }

var _keep: [DispatchSourceSignal] = []
func cleanup() {
    AudioHardwareDestroyAggregateDevice(aggID)
    AudioHardwareDestroyProcessTap(tapID)
}
for sig in [SIGINT, SIGTERM, SIGPIPE, SIGHUP] {
    signal(sig, SIG_IGN)
    let src = DispatchSource.makeSignalSource(signal: sig, queue: .main)
    src.setEventHandler { cleanup(); exit(0) }
    src.resume()
    _keep.append(src)
}

let rate = Int(fmt.mSampleRate)
let channels = Int(fmt.mChannelsPerFrame)
let interleaved = (fmt.mFormatFlags & kAudioFormatFlagIsNonInterleaved) == 0
if probeSeconds == nil {
    FileHandle.standardOutput.write("STEEZYTAP rate=\(rate) ch=2 fmt=f32le\n".data(using: .utf8)!)
}

var peak: Float = 0
var outBuf = [Float](repeating: 0, count: 8192)
let queue = DispatchQueue(label: "steezy.tap.io", qos: .userInteractive)
// macOS holds the next two calls until the person answers the permission prompt.
// Say so on stderr, so the app can tell them to look for it.
let waitNote = DispatchWorkItem {
    FileHandle.standardError.write("steezy-tap: waiting for System Audio Recording permission\n".data(using: .utf8)!)
}
DispatchQueue.global().asyncAfter(deadline: .now() + 1.5, execute: waitNote)
var procID: AudioDeviceIOProcID?
st = AudioDeviceCreateIOProcIDWithBlock(&procID, aggID, queue) { _, inData, _, _, _ in
    let abl = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: inData))
    guard abl.count > 0, let p0 = abl[0].mData else { return }
    var frames: Int
    if interleaved {
        frames = Int(abl[0].mDataByteSize) / (4 * max(channels, 1))
    } else {
        frames = Int(abl[0].mDataByteSize) / 4
    }
    if outBuf.count < frames * 2 { outBuf = [Float](repeating: 0, count: frames * 2) }
    let a = p0.assumingMemoryBound(to: Float.self)
    for f in 0..<frames {
        var l: Float, r: Float
        if interleaved {
            l = a[f * channels]
            r = channels > 1 ? a[f * channels + 1] : l
        } else {
            l = a[f]
            r = (abl.count > 1 && abl[1].mData != nil) ? abl[1].mData!.assumingMemoryBound(to: Float.self)[f] : l
        }
        outBuf[f * 2] = l; outBuf[f * 2 + 1] = r
        peak = max(peak, abs(l), abs(r))
    }
    if probeSeconds == nil {
        let n = outBuf.withUnsafeBytes { raw in fwrite(raw.baseAddress, 1, frames * 8, stdout) }
        fflush(stdout)
        if n < frames * 8 { cleanup(); exit(0) }   // reader went away
    }
}
if st != noErr { cleanup(); fail(5, "IO proc failed (\(st))") }
st = AudioDeviceStart(aggID, procID)
if st != noErr { cleanup(); fail(5, "start failed (\(st))") }
waitNote.cancel()
FileHandle.standardError.write("steezy-tap: capturing\n".data(using: .utf8)!)

if let secs = probeSeconds {
    DispatchQueue.main.asyncAfter(deadline: .now() + secs) {
        print(String(format: "peak=%.4f rate=%d", peak, rate))
        fflush(stdout)
        AudioDeviceStop(aggID, procID)
        cleanup()
        exit(0)
    }
}
dispatchMain()
